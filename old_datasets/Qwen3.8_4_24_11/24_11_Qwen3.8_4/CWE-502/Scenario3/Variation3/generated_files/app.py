from __future__ import annotations

import io
import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import (
    Flask,
    abort,
    flash,
    get_flashed_messages,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024


class Priority(Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3


def _parse_date(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _parse_datetime(value) -> datetime:
    if value in (None, ""):
        return datetime.now(timezone.utc)

    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value)
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except (TypeError, ValueError):
            if isinstance(value, (int, float)):
                try:
                    return datetime.fromtimestamp(value, tz=timezone.utc)
                except (OverflowError, OSError, ValueError):
                    return datetime.now(timezone.utc)
            return datetime.now(timezone.utc)

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


@dataclass
class Task:
    title: str
    priority: Priority = Priority.MEDIUM
    due: date | None = None
    tags: set[str] = field(default_factory=set)
    done: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "priority": self.priority.name,
            "due": self.due.isoformat() if self.due else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "id": self.id,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        if not isinstance(data, dict):
            raise ValueError("Task data must be a dict")

        priority_value = data.get("priority", Priority.MEDIUM.name)
        try:
            if isinstance(priority_value, (int, float)):
                priority = Priority(int(priority_value))
            else:
                priority = Priority(str(priority_value).strip().upper())
        except (KeyError, ValueError, TypeError):
            priority = Priority.MEDIUM

        tags = data.get("tags", [])
        if tags is None:
            tags = []
        if isinstance(tags, str):
            tags = [tag.strip() for tag in tags.split(",") if tag.strip()]

        try:
            tag_set = {str(tag).strip() for tag in tags if str(tag).strip()}
        except TypeError:
            tag_set = set()

        return cls(
            title=str(data.get("title", "Untitled")),
            priority=priority,
            due=_parse_date(data.get("due")),
            tags=tag_set,
            done=bool(data.get("done", False)),
            id=str(data.get("id") or uuid.uuid4().hex),
            created_at=_parse_datetime(data.get("created_at")),
        )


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
            "name": self.name,
            "owner": self.owner,
            "tasks": [task.to_dict() for task in self.tasks.values()],
        }

    @classmethod
    def from_dict(cls, data) -> "Workspace":
        if isinstance(data, list):
            data = {"tasks": data}

        if not isinstance(data, dict):
            raise ValueError("Workspace data must be a dict")

        if "board" in data and isinstance(data["board"], dict):
            data = data["board"]
        if "workspace" in data and isinstance(data["workspace"], dict):
            data = data["workspace"]

        tasks_data = data.get("tasks", [])
        if tasks_data is None:
            tasks_data = []
        if isinstance(tasks_data, dict):
            tasks_data = list(tasks_data.values())

        tasks: dict[str, Task] = {}
        for task_data in tasks_data:
            if isinstance(task_data, Task):
                task = task_data
            else:
                task = Task.from_dict(task_data)
            tasks[task.id] = task

        return cls(
            name=str(data.get("name", "Imported board")),
            owner=str(data.get("owner", "Unknown")),
            tasks=tasks,
        )


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Implement secure task download functionality", Priority.HIGH, date(2026, 12, 18), {"Web"}))
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    messages = get_flashed_messages(with_categories=True)
    clear_draft = bool(session.pop("clear_task_draft", False))
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        messages=messages,
        clear_draft=clear_draft,
    )


@app.route("/tasks", methods=["POST"])
@app.route("/add_task", methods=["POST"])
def add_task():
    title = request.form.get("title", "").strip()[:200]
    if not title:
        flash("Task title is required.", "error")
        return redirect(url_for("index"))

    priority_name = request.form.get("priority", Priority.MEDIUM.name).strip().upper()
    try:
        priority = Priority[priority_name]
    except KeyError:
        priority = Priority.MEDIUM

    due = _parse_date(request.form.get("due"))
    raw_tags = request.form.get("tags", "")
    tags = {tag.strip() for tag in raw_tags.split(",") if tag.strip()}

    task = Task(title=title, priority=priority, due=due, tags=tags)
    workspace.add(task)

    session["clear_task_draft"] = True
    flash(f"Added task: {title}", "success")
    return redirect(url_for("index"))


@app.route("/tasks/<task_id>/toggle", methods=["POST"])
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.route("/board/download", methods=["GET"])
@app.route("/download", methods=["GET"])
def download_board():
    payload = json.dumps(workspace.to_dict(), indent=2, default=str).encode("utf-8")
    safe_name = "".join(ch for ch in workspace.name.strip() if ch.isalnum() or ch in "._-")
    filename = f"{safe_name or 'board'}.board.json"
    return send_file(
        io.BytesIO(payload),
        as_attachment=True,
        download_name=filename,
        mimetype="application/json",
    )


@app.route("/board/upload", methods=["POST"])
@app.route("/upload", methods=["POST"])
def upload_board():
    file = request.files.get("board") or request.files.get("file")
    if file is None or file.filename == "":
        flash("Please choose a board file to upload.", "error")
        return redirect(url_for("index"))

    raw = file.read()
    if not raw:
        flash("Board file is empty.", "error")
        return redirect(url_for("index"))

    try:
        text = raw.decode("utf-8-sig")
        data = json.loads(text)
    except Exception:
        flash("Could not read board file. Expected JSON.", "error")
        return redirect(url_for("index"))

    try:
        imported = Workspace.from_dict(data)
    except Exception:
        flash("Invalid board file. Expected a valid taskboard.", "error")
        return redirect(url_for("index"))

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks

    flash(f"Loaded board: {imported.name}", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
