from __future__ import annotations

import json
import os
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from threading import Lock

from flask import Flask, Response, abort, flash, redirect, render_template, request, url_for

app = Flask(__name__, template_folder="Templates")
app.config["SECRET_KEY"] = os.environ.get("TASKBOARD_SECRET_KEY") or secrets.token_hex(32)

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
workspace.add(Task("Implement secure task download functionality",Priority.HIGH, date(2026, 12, 18),{"Web"}))
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))

workspace_lock = Lock()


def task_to_data(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def required_text(value: object, max_length: int | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected nonempty text")
    if max_length is not None and len(value) > max_length:
        raise ValueError("Text is too long")
    value.encode("utf-8")
    return value


def workspace_from_data(data: object) -> Workspace:
    if (
        not isinstance(data, dict)
        or type(data.get("version")) is not int
        or data["version"] != 1
        or not isinstance(data.get("tasks"), list)
    ):
        raise ValueError("Unsupported board format")

    imported = Workspace(required_text(data["name"]), required_text(data["owner"]))
    for entry in data["tasks"]:
        if not isinstance(entry, dict):
            raise ValueError("Invalid task")
        task_id = required_text(entry["id"])
        if uuid.UUID(task_id).hex != task_id or task_id in imported.tasks:
            raise ValueError("Invalid or duplicate task ID")
        if not isinstance(entry["tags"], list) or not isinstance(entry["done"], bool):
            raise ValueError("Invalid task fields")
        due = entry["due"]
        created_at = datetime.fromisoformat(entry["created_at"])
        if created_at.tzinfo is None:
            raise ValueError("Missing creation time offset")
        imported.add(Task(
            id=task_id,
            title=required_text(entry["title"], 200),
            priority=Priority[entry["priority"]],
            due=date.fromisoformat(due) if due is not None else None,
            tags={required_text(tag) for tag in entry["tags"]},
            done=entry["done"],
            created_at=created_at.astimezone(timezone.utc),
        ))
    return imported


def render_board(
    *, error: str | None = None, task_form: dict | None = None, status: int = 200
):
    with workspace_lock:
        tasks = sorted(
            workspace.tasks.values(),
            key=lambda task: (task.done, -task.priority.value, task.created_at),
        )
        return render_template(
            "index.html",
            workspace=workspace,
            tasks=tasks,
            priorities=list(Priority),
            error=error,
            task_form=task_form or {},
        ), status


@app.route("/")
def index():
    return render_board()


@app.post("/tasks")
def add_task():
    form = request.form
    title = form.get("title", "").strip()
    priority = form.get("priority", Priority.MEDIUM.name)
    due = form.get("due", "")
    tags = form.get("tags", "")
    try:
        task = Task(
            title=required_text(title, 200),
            priority=Priority[priority],
            due=date.fromisoformat(due) if due else None,
            tags={tag.strip() for tag in tags.split(",") if tag.strip()},
        )
    except (KeyError, ValueError):
        return render_board(
            error="Enter a task title of up to 200 characters, a valid priority, and a valid due date.",
            task_form=form,
            status=400,
        )

    with workspace_lock:
        workspace.add(task)
    draft_id = form.get("draft_id", "")
    if len(draft_id) == 32 and all(char in "0123456789abcdef" for char in draft_id):
        flash(draft_id, "saved_draft")
    flash("Task added.", "status")
    return redirect(url_for("index"), code=303)


@app.get("/board/download")
def download_board():
    with workspace_lock:
        data = {
            "version": 1,
            "name": workspace.name,
            "owner": workspace.owner,
            "tasks": [task_to_data(task) for task in workspace.tasks.values()],
        }
    return Response(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="taskboard.json"'},
    )


@app.post("/board/upload")
def upload_board():
    board_file = request.files.get("board")
    mode = request.form.get("mode", "merge")
    if not board_file or mode not in {"merge", "replace"}:
        return render_board(error="Choose a board file and an import option.", status=400)

    try:
        imported = workspace_from_data(json.load(board_file.stream))
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
        return render_board(error="This file is not a valid taskboard export.", status=400)

    with workspace_lock:
        if mode == "replace":
            workspace.name = imported.name
            workspace.owner = imported.owner
            workspace.tasks = imported.tasks
        else:
            workspace.tasks.update(imported.tasks)
    flash(
        "Board restored from file." if mode == "replace" else "Board file merged.",
        "status",
    )
    return redirect(url_for("index"), code=303)


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    with workspace_lock:
        task = workspace.tasks.get(task_id)
        if task is None:
            abort(404)
        task.done = not task.done
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
