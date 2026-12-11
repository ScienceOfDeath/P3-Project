from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, flash, redirect, render_template, request, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MB upload limit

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

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",workspace=workspace, tasks=tasks, priorities=list(Priority)
    )

@app.post("/tasks")
def add_task():
    title = request.form.get("title","").strip()
    if not title or len(title) > 200:
        abort(400)
    
    try:
        priority = Priority[request.form.get("priority","MEDIUM")]
    except KeyError:
        abort(400)
    tags = {t.strip().lower() for t in request.form.get("tags","").split(",") if t.strip()}

    due_raw = request.form.get("due", "")
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index"))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

def _safe_filename(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name.strip()).strip("-._").lower()
    return f"{slug or 'board'}.json"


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
        raise ValueError("Board data must be a JSON object.")

    name = data.get("name")
    owner = data.get("owner")
    tasks_raw = data.get("tasks")

    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
        raise ValueError("Invalid workspace name.")
    if not isinstance(owner, str) or not owner.strip() or len(owner.strip()) > 200:
        raise ValueError("Invalid workspace owner.")
    if not isinstance(tasks_raw, list):
        raise ValueError("Tasks must be a list.")

    ws = Workspace(name=name.strip(), owner=owner.strip())
    for item in tasks_raw:
        if not isinstance(item, dict):
            raise ValueError("Each task must be a JSON object.")

        title = item.get("title")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
            raise ValueError("Invalid task title.")

        priority_raw = item.get("priority", "MEDIUM")
        if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
            raise ValueError("Invalid task priority.")
        priority = Priority[priority_raw]

        due_raw = item.get("due")
        if due_raw is None or due_raw == "":
            due = None
        elif isinstance(due_raw, str):
            try:
                due = date.fromisoformat(due_raw)
            except ValueError as exc:
                raise ValueError("Invalid task due date.") from exc
        else:
            raise ValueError("Invalid task due date.")

        tags_raw = item.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
            raise ValueError("Invalid task tags.")
        tags = {t.strip().lower() for t in tags_raw if t.strip()}

        done = item.get("done", False)
        if not isinstance(done, bool):
            raise ValueError("Invalid task done flag.")

        task_id = item.get("id")
        if task_id is None:
            task_id = uuid.uuid4().hex
        elif not isinstance(task_id, str) or not task_id.strip() or len(task_id.strip()) > 64:
            raise ValueError("Invalid task id.")
        else:
            task_id = task_id.strip()

        created_raw = item.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str):
            try:
                created_at = datetime.fromisoformat(created_raw)
            except ValueError as exc:
                raise ValueError("Invalid task created_at timestamp.") from exc
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            raise ValueError("Invalid task created_at timestamp.")

        ws.add(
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

    return ws


@app.get("/board/export")
def export_board():
    payload = json.dumps(serialize_workspace(workspace), indent=2)
    filename = _safe_filename(workspace.name)
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/board/import")
def import_board():
    global workspace
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        abort(400, description="No board file uploaded.")

    try:
        raw_text = uploaded.read().decode("utf-8")
        data = json.loads(raw_text)
        new_workspace = deserialize_workspace(data)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        abort(400, description=f"Invalid board file: {exc}")

    workspace = new_workspace
    flash("Board uploaded successfully.")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()