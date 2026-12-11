from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, flash, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

DRAFT_KEY = "task_draft"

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
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "id": task.id,
        "created_at": task.created_at.isoformat(),
    }

def task_from_dict(data: dict) -> Task:
    title = str(data.get("title", "")).strip()
    if not title:
        raise ValueError("task title is required")

    priority_raw = data.get("priority", "MEDIUM")
    try:
        if isinstance(priority_raw, int):
            priority = Priority(priority_raw)
        else:
            priority = Priority[str(priority_raw).strip().upper()]
    except (KeyError, ValueError):
        priority = Priority.MEDIUM

    due = None
    due_raw = data.get("due")
    if due_raw:
        try:
            due = date.fromisoformat(str(due_raw)[:10])
        except ValueError:
            raise ValueError("invalid due date")

    tags_raw = data.get("tags") or []
    if isinstance(tags_raw, str):
        tags_raw = [part.strip() for part in tags_raw.split(",")]
    tags = {str(tag).strip() for tag in tags_raw if str(tag).strip()}

    done_raw = data.get("done", False)
    if isinstance(done_raw, str):
        done = done_raw.strip().lower() in {"1", "true", "yes", "y"}
    else:
        done = bool(done_raw)

    created_at = datetime.now(timezone.utc)
    created_raw = data.get("created_at")
    if created_raw:
        try:
            created_at = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
        except ValueError:
            try:
                created_at = datetime.combine(
                    date.fromisoformat(str(created_raw)[:10]),
                    datetime.min.time(),
                    tzinfo=timezone.utc,
                )
            except ValueError:
                created_at = datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)

    task_id = str(data.get("id") or uuid.uuid4().hex)
    return Task(
        title=title,
        priority=priority,
        due=due,
        tags=tags,
        done=done,
        id=task_id,
        created_at=created_at,
    )

def workspace_to_dict(ws: Workspace) -> dict:
    return {
        "format": "taskboard-json",
        "version": 1,
        "name": ws.name,
        "owner": ws.owner,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [task_to_dict(task) for task in ws.tasks.values()],
    }

def import_workspace(data: dict, target: Workspace) -> tuple[int, int]:
    if not isinstance(data, dict):
        raise ValueError("board file must contain a JSON object")

    tasks = data.get("tasks") or []
    if isinstance(tasks, dict):
        tasks = list(tasks.values())
    if not isinstance(tasks, list):
        raise ValueError("board file must contain a 'tasks' list")

    imported = 0
    skipped = 0
    for item in tasks:
        if not isinstance(item, dict):
            skipped += 1
            continue
        try:
            task = task_from_dict(item)
        except ValueError:
            skipped += 1
            continue
        target.add(task)
        imported += 1

    return imported, skipped

def draft_from_form(form) -> dict:
    return {
        "title": form.get("title", ""),
        "priority": form.get("priority", "MEDIUM"),
        "due": form.get("due", ""),
        "tags": form.get("tags", ""),
    }

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    draft = request.session.get(DRAFT_KEY, {})
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        draft=draft,
    )

@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()[:200]
    if not title:
        flash("Task title is required.", "error")
        return redirect(url_for("index"))

    priority_name = request.form.get("priority", "MEDIUM").strip().upper()
    try:
        priority = Priority[priority_name]
    except KeyError:
        priority = Priority.MEDIUM

    due = None
    due_raw = request.form.get("due", "").strip()
    if due_raw:
        try:
            due = date.fromisoformat(due_raw[:10])
        except ValueError:
            flash("Invalid due date. The task was added without a due date.", "warning")

    tags = {tag.strip() for tag in request.form.get("tags", "").split(",") if tag.strip()}
    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    request.session.pop(DRAFT_KEY, None)
    flash("Task added.", "success")
    return redirect(url_for("index", added="1"))

@app.post("/draft")
def save_draft():
    request.session[DRAFT_KEY] = draft_from_form(request.form)
    return "", 204

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

@app.get("/board/download")
def download_board():
    payload = json.dumps(workspace_to_dict(workspace), indent=2).encode("utf-8")
    filename = secure_filename(f"{workspace.name}.taskboard.json") or "taskboard.json"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.post("/board/upload")
def upload_board():
    file = request.files.get("board")
    if file is None or not file.filename:
        flash("Please choose a taskboard file to upload.", "error")
        return redirect(url_for("index"))

    filename = secure_filename(file.filename) or "taskboard.json"
    try:
        data = json.loads(file.read().decode("utf-8-sig"))
        imported, skipped = import_workspace(data, workspace)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        flash(f"Could not import board: {exc}", "error")
        return redirect(url_for("index"))

    if imported:
        flash(f"Imported {imported} task(s) from {filename}.", "success")
    if skipped:
        flash(f"Skipped {skipped} invalid task(s).", "warning")
    if not imported and not skipped:
        flash("No tasks were found in the uploaded board.", "warning")

    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
