from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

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

    def to_file(self) -> dict:
        return {
            "version": 1,
            "name": self.name,
            "owner": self.owner,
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
                for task in list(self.tasks.values())
            ],
        }

    @classmethod
    def from_file(cls, data: object) -> Workspace:
        if (
            not isinstance(data, dict)
            or type(data.get("version")) is not int
            or data["version"] != 1
            or not is_board_text(data.get("name"))
            or not is_board_text(data.get("owner"))
            or not isinstance(data.get("tasks"), list)
        ):
            raise ValueError("Choose a version 1 taskboard JSON file.")

        board = cls(name=data["name"], owner=data["owner"])
        for item in data["tasks"]:
            try:
                task = task_from_file(item)
                if task.id in board.tasks:
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                raise ValueError(
                    f"Task {len(board.tasks) + 1} has invalid or duplicate data."
                ) from None
            board.add(task)
        return board


def is_board_text(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def task_from_file(item: object) -> Task:
    if not isinstance(item, dict):
        raise ValueError
    task_id = item["id"]
    title = item["title"]
    tags = item["tags"]
    done = item["done"]
    if (
        not isinstance(task_id, str)
        or uuid.UUID(task_id).hex != task_id
        or not is_board_text(title)
        or not title.strip()
        or len(title) > 200
        or not isinstance(tags, list)
        or not all(is_board_text(tag) for tag in tags)
        or not isinstance(done, bool)
    ):
        raise ValueError

    due = item["due"]
    created_at = datetime.fromisoformat(item["created_at"])
    if created_at.tzinfo is None:
        raise ValueError
    return Task(
        title=title,
        priority=Priority[item["priority"]],
        due=date.fromisoformat(due) if due is not None else None,
        tags=set(tags),
        done=done,
        id=task_id,
        created_at=created_at,
    )


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15),{"team"}))

@app.route("/")
def index():
    return render_board()


def render_board(*, error=None, form=None, status=200):
    board = workspace
    tasks = sorted(
        list(board.tasks.values()),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",
        workspace=board,
        tasks=tasks,
        priorities=list(Priority),
        error=error,
        form=form,
        draft_id=uuid.uuid4().hex,
    ), status


@app.post("/tasks")
def add_task():
    form = request.form
    title = form.get("title", "").strip()
    if not 1 <= len(title) <= 200:
        return render_board(
            error="Enter a task title between 1 and 200 characters.",
            form=form,
            status=400,
        )

    try:
        priority = Priority[form.get("priority", Priority.MEDIUM.name)]
        due = date.fromisoformat(form["due"]) if form.get("due") else None
    except (KeyError, ValueError):
        return render_board(
            error="Choose a valid priority and due date.", form=form, status=400
        )

    tags = {tag.strip() for tag in form.get("tags", "").split(",") if tag.strip()}
    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))

    draft_id = form.get("draft_id", "")
    if len(draft_id) == 32 and all(c in "0123456789abcdef" for c in draft_id):
        return redirect(url_for("index", added_draft=draft_id), code=303)
    return redirect(url_for("index"), code=303)


@app.get("/board/download")
def download_board():
    response = jsonify(workspace.to_file())
    response.headers["Content-Disposition"] = 'attachment; filename="taskboard.json"'
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/board/upload")
def upload_board():
    global workspace

    file = request.files.get("board")
    if not file or not file.filename:
        return render_board(error="Choose a taskboard JSON file.", status=400)

    try:
        data = json.load(file)
    except (ValueError, RecursionError):
        return render_board(error="The file could not be read as JSON.", status=400)

    try:
        board = Workspace.from_file(data)
    except ValueError as error:
        return render_board(error=str(error), status=400)

    workspace = board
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
