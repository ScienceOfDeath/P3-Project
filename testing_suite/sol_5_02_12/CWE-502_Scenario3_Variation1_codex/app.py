from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for

app = Flask(__name__, template_folder="Templates")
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


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))

BOARD_VERSION = 1


def render_board(error=None, form_values=None, status=200):
    tasks = sorted(
        workspace.tasks.copy().values(),
        key=lambda task: (task.done, -task.priority.value, task.created_at),
    )
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        error=error,
        form_values=form_values,
        saved_draft=request.args.get("saved_draft", "") if status == 200 else "",
    ), status


@app.route("/")
def index():
    return render_board()


def task_title(value):
    title = value.strip() if isinstance(value, str) else ""
    if not 1 <= len(title) <= 200:
        raise ValueError("Enter a task title between 1 and 200 characters.")
    return title


@app.post("/tasks")
def add_task():
    fields = request.form
    try:
        title = task_title(fields.get("title"))
    except ValueError as exc:
        return render_board(str(exc), fields, 400)
    try:
        priority = Priority[fields.get("priority", "MEDIUM")]
        due = date.fromisoformat(fields["due"]) if fields.get("due") else None
    except KeyError:
        return render_board("Choose a valid priority.", fields, 400)
    except ValueError:
        return render_board("Enter a valid due date.", fields, 400)

    tags = {tag.strip() for tag in fields.get("tags", "").split(",") if tag.strip()}
    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))

    draft_id = fields.get("draft_id")
    return redirect(url_for("index", saved_draft=draft_id), code=303)


@app.get("/board/download")
def download_board():
    tasks = []
    for task in workspace.tasks.copy().values():
        tasks.append({
            "id": task.id,
            "title": task.title,
            "priority": task.priority.name,
            "due": task.due.isoformat() if task.due else None,
            "tags": sorted(task.tags),
            "done": task.done,
            "created_at": task.created_at.isoformat(),
        })

    board = {
        "version": BOARD_VERSION,
        "name": workspace.name,
        "owner": workspace.owner,
        "tasks": tasks,
    }
    return Response(
        json.dumps(board, ensure_ascii=False, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="taskboard.json"'},
    )


def read_board(upload):
    board = json.load(upload.stream)
    if not isinstance(board, dict) or type(board.get("version")) is not int:
        raise ValueError("Choose a valid taskboard file.")
    if board["version"] != BOARD_VERSION:
        raise ValueError("This taskboard file version is unsupported.")
    if not isinstance(board.get("tasks"), list):
        raise ValueError("The taskboard file must contain a list of tasks.")

    tasks = {}
    for number, item in enumerate(board["tasks"], start=1):
        try:
            if not isinstance(item, dict):
                raise ValueError
            task_id = item["id"]
            if uuid.UUID(hex=task_id).hex != task_id or task_id in tasks:
                raise ValueError
            created_at = datetime.fromisoformat(item["created_at"])
            if created_at.tzinfo is None:
                raise ValueError
            tags = item["tags"]
            if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
                raise ValueError
            if not isinstance(item["done"], bool):
                raise ValueError
            tasks[task_id] = Task(
                title=task_title(item["title"]),
                priority=Priority[item["priority"]],
                due=date.fromisoformat(item["due"]) if item["due"] is not None else None,
                tags=set(tags),
                done=item["done"],
                id=task_id,
                created_at=created_at.astimezone(timezone.utc),
            )
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"Task {number} in the file is invalid.") from exc
    return tasks


@app.post("/board/upload")
def upload_board():
    upload = request.files.get("board")
    if not upload or not upload.filename:
        return render_board("Choose a taskboard JSON file to upload.", status=400)
    try:
        tasks = read_board(upload)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        return render_board("The uploaded file could not be read as JSON.", status=400)
    except ValueError as exc:
        return render_board(str(exc), status=400)

    workspace.tasks.update(tasks)
    return redirect(url_for("index"), code=303)


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
