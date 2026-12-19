from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"

for _candidate in ("Templates", "templates"):
    _candidate_path = os.path.join(app.root_path, _candidate)
    if os.path.isfile(os.path.join(_candidate_path, "index.html")):
        app.template_folder = _candidate_path
        break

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
workspace.add(Task("Implement secure task download functionality", Priority.HIGH, date(2026, 12, 18), {"Web"}))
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
        "tasks": [task_to_dict(task) for task in ws.tasks.values()],
    }

def parse_priority(value: object) -> Priority:
    if isinstance(value, int):
        try:
            return Priority(value)
        except ValueError:
            pass

    if isinstance(value, str):
        value_str = value.strip().upper()
        if value_str.isdigit():
            try:
                return Priority(int(value_str))
            except ValueError:
                pass
        try:
            return Priority[value_str]
        except KeyError:
            pass

    return Priority.MEDIUM

def parse_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)

def parse_task(data: object) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Each task must be a JSON object.")

    title = str(data.get("title", "")).strip()
    if not title:
        raise ValueError("Task title is required.")
    if len(title) > 200:
        raise ValueError("Task title must be 200 characters or fewer.")

    priority = parse_priority(data.get("priority", "MEDIUM"))

    due_raw = data.get("due")
    if due_raw in (None, ""):
        due = None
    else:
        due = date.fromisoformat(str(due_raw))

    tags_raw = data.get("tags", [])
    if isinstance(tags_raw, str):
        tags = {tag.strip() for tag in tags_raw.split(",") if tag.strip()}
    elif isinstance(tags_raw, (list, tuple, set)):
        tags = {str(tag).strip() for tag in tags_raw if tag is not None and str(tag).strip()}
    else:
        tags = set()

    done = parse_bool(data.get("done", False))
    task_id = str(data.get("id") or uuid.uuid4().hex)

    created_raw = data.get("created_at")
    if created_raw:
        created_raw = str(created_raw).replace("Z", "+00:00")
        try:
            created_at = datetime.fromisoformat(created_raw)
        except ValueError as exc:
            raise ValueError("Invalid created_at value.") from exc
    else:
        created_at = datetime.now(timezone.utc)

    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)

    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )

def parse_workspace_payload(payload: object) -> tuple[str | None, str | None, list[Task]]:
    if isinstance(payload, list):
        tasks_raw = payload
        name = None
        owner = None
    elif isinstance(payload, dict):
        tasks_raw = payload.get("tasks", [])
        name = str(payload.get("name", "")).strip() or None
        owner = str(payload.get("owner", "")).strip() or None
    else:
        raise ValueError("Board file must be a JSON object or list.")

    if isinstance(tasks_raw, dict):
        tasks_raw = list(tasks_raw.values())
    if not isinstance(tasks_raw, list):
        raise ValueError("tasks must be a list.")

    tasks = [parse_task(item) for item in tasks_raw]
    return name, owner, tasks

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority)
    )

@app.route("/tasks", methods=["POST"])
@app.route("/add", methods=["POST"])
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        abort(400)
    if len(title) > 200:
        abort(400)

    priority = parse_priority(request.form.get("priority", "MEDIUM"))

    due_raw = request.form.get("due") or None
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            abort(400)
    else:
        due = None

    tags_raw = request.form.get("tags", "")
    tags = {tag.strip() for tag in tags_raw.split(",") if tag.strip()}

    task = Task(title=title, priority=priority, due=due, tags=tags)
    workspace.add(task)
    return redirect(url_for("index", added="1"))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

@app.route("/download")
@app.route("/board/download")
@app.route("/export")
def download_board():
    payload = workspace_to_dict(workspace)
    data = json.dumps(payload, indent=2).encode("utf-8")
    base = workspace.name.strip().replace(" ", "_").replace("/", "_").replace('"', "")
    base = "".join(ch for ch in base if ch.isalnum() or ch in "._-")
    filename = f"{base or 'board'}.json"
    return Response(
        data,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.route("/upload", methods=["POST"])
@app.route("/import", methods=["POST"])
@app.route("/board/upload", methods=["POST"])
def upload_board():
    file = request.files.get("board")
    if file is None or not file.filename:
        abort(400)

    try:
        payload = json.loads(file.read().decode("utf-8-sig"))
        name, owner, tasks = parse_workspace_payload(payload)
    except Exception:
        abort(400)

    mode = request.form.get("mode", "merge")
    if mode == "replace":
        workspace.tasks.clear()
        if name:
            workspace.name = name
        if owner:
            workspace.owner = owner

    for task in tasks:
        workspace.add(task)

    return redirect(url_for("index", uploaded="1"))

if __name__ == "__main__":
    app.run()
