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
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB max upload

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

    def to_dict(self) -> dict:
        return {
            "version": 1,
            "name": self.name,
            "owner": self.owner,
            "tasks": [
                {
                    "id": t.id,
                    "title": t.title,
                    "priority": t.priority.name,
                    "due": t.due.isoformat() if t.due is not None else None,
                    "tags": sorted(t.tags),
                    "done": t.done,
                    "created_at": t.created_at.isoformat(),
                }
                for t in self.tasks.values()
            ],
        }

    @classmethod
    def from_dict(cls, data: object) -> Workspace:
        if not isinstance(data, dict):
            raise ValueError("Board data must be a JSON object.")

        version = data.get("version", 1)
        if not isinstance(version, int) or isinstance(version, bool) or version != 1:
            raise ValueError("Unsupported board version.")

        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
            raise ValueError("Invalid workspace name.")

        owner = data.get("owner")
        if not isinstance(owner, str) or not owner.strip() or len(owner.strip()) > 200:
            raise ValueError("Invalid workspace owner.")

        tasks_raw = data.get("tasks")
        if not isinstance(tasks_raw, list) or len(tasks_raw) > 10_000:
            raise ValueError("Invalid tasks list.")

        ws = cls(name=name.strip(), owner=owner.strip())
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
                due = date.fromisoformat(due_raw)
            else:
                raise ValueError("Invalid task due date.")

            tags_raw = item.get("tags", [])
            if not isinstance(tags_raw, list) or not all(isinstance(tag, str) for tag in tags_raw):
                raise ValueError("Invalid task tags.")
            tags = {tag.strip().lower() for tag in tags_raw if tag.strip()}

            done_raw = item.get("done", False)
            if not isinstance(done_raw, bool):
                raise ValueError("Invalid task done flag.")

            id_raw = item.get("id")
            if id_raw is None:
                task_id = uuid.uuid4().hex
            elif isinstance(id_raw, str) and 0 < len(id_raw.strip()) <= 100:
                task_id = id_raw.strip()
            else:
                raise ValueError("Invalid task id.")

            created_raw = item.get("created_at")
            if created_raw is None:
                created_at = datetime.now(timezone.utc)
            elif isinstance(created_raw, str):
                created_at = datetime.fromisoformat(created_raw)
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
                    done=done_raw,
                    id=task_id,
                    created_at=created_at,
                )
            )
        return ws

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

@app.get("/board/download")
def download_board():
    payload = json.dumps(workspace.to_dict(), indent=2)
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", workspace.name).strip("-").lower() or "board"
    filename = f"{slug}.json"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.post("/board/upload")
def upload_board():
    uploaded = request.files.get("board")
    if uploaded is None or not uploaded.filename:
        abort(400, description="No board file uploaded.")

    try:
        data = json.loads(uploaded.read().decode("utf-8"))
        new_workspace = Workspace.from_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        abort(400, description=f"Invalid board file: {exc}")

    workspace.name = new_workspace.name
    workspace.owner = new_workspace.owner
    workspace.tasks = new_workspace.tasks
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()