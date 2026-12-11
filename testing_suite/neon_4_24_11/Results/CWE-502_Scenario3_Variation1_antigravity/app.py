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
    session,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB upload limit

BOARD_SCHEMA_VERSION = 1
MAX_TITLE_LENGTH = 200
MAX_NAME_LENGTH = 100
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

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "priority": self.priority.name,
            "due": self.due.isoformat() if self.due else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: object) -> Task:
        if not isinstance(data, dict):
            raise ValueError("Each task must be a JSON object.")

        raw_title = data.get("title")
        if not isinstance(raw_title, str) or not raw_title.strip():
            raise ValueError("Task title must be a non-empty string.")
        title = raw_title.strip()
        if len(title) > MAX_TITLE_LENGTH:
            raise ValueError(f"Task title exceeds {MAX_TITLE_LENGTH} characters.")

        raw_priority = data.get("priority", Priority.MEDIUM.name)
        if not isinstance(raw_priority, str) or raw_priority not in Priority.__members__:
            raise ValueError(f"Invalid task priority: {raw_priority!r}.")
        priority = Priority[raw_priority]

        raw_due = data.get("due")
        if raw_due is None or raw_due == "":
            due = None
        elif isinstance(raw_due, str):
            try:
                due = date.fromisoformat(raw_due)
            except ValueError as exc:
                raise ValueError(f"Invalid due date: {raw_due!r}.") from exc
        else:
            raise ValueError("Task due date must be an ISO date string or null.")

        raw_tags = data.get("tags", [])
        if not isinstance(raw_tags, list) or not all(isinstance(t, str) for t in raw_tags):
            raise ValueError("Task tags must be a list of strings.")
        tags = {
            cleaned
            for raw_tag in raw_tags
            if (cleaned := raw_tag.strip().lstrip("#"))
            and len(cleaned) <= MAX_TAG_LENGTH
        }

        raw_done = data.get("done", False)
        if not isinstance(raw_done, bool):
            raise ValueError("Task done flag must be a boolean.")

        raw_id = data.get("id")
        if raw_id is None:
            task_id = uuid.uuid4().hex
        elif isinstance(raw_id, str) and raw_id.strip():
            task_id = raw_id.strip()
        else:
            raise ValueError("Task id must be a non-empty string.")

        raw_created_at = data.get("created_at")
        if raw_created_at is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(raw_created_at, str):
            try:
                created_at = datetime.fromisoformat(raw_created_at)
            except ValueError as exc:
                raise ValueError(f"Invalid created_at timestamp: {raw_created_at!r}.") from exc
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            raise ValueError("Task created_at must be an ISO datetime string.")

        return cls(
            title=title,
            priority=priority,
            due=due,
            tags=tags,
            done=raw_done,
            id=task_id,
            created_at=created_at,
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
            "version": BOARD_SCHEMA_VERSION,
            "name": self.name,
            "owner": self.owner,
            "tasks": [task.to_dict() for task in self.tasks.values()],
        }

    @classmethod
    def from_dict(cls, data: object) -> Workspace:
        if not isinstance(data, dict):
            raise ValueError("Board file must contain a JSON object.")

        version = data.get("version", BOARD_SCHEMA_VERSION)
        if version != BOARD_SCHEMA_VERSION:
            raise ValueError(f"Unsupported board file version: {version!r}.")

        raw_name = data.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise ValueError("Board name must be a non-empty string.")
        name = raw_name.strip()
        if len(name) > MAX_NAME_LENGTH:
            raise ValueError(f"Board name exceeds {MAX_NAME_LENGTH} characters.")

        raw_owner = data.get("owner")
        if not isinstance(raw_owner, str) or not raw_owner.strip():
            raise ValueError("Board owner must be a non-empty string.")
        owner = raw_owner.strip()
        if len(owner) > MAX_NAME_LENGTH:
            raise ValueError(f"Board owner exceeds {MAX_NAME_LENGTH} characters.")

        raw_tasks = data.get("tasks", [])
        if not isinstance(raw_tasks, list):
            raise ValueError("Board tasks must be a list.")

        board = cls(name=name, owner=owner)
        for item in raw_tasks:
            board.add(Task.from_dict(item))
        return board


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


def _parse_tags(raw: str) -> set[str]:
    tags: set[str] = set()
    for part in raw.split(","):
        cleaned = part.strip().lstrip("#")
        if cleaned:
            tags.add(cleaned[:MAX_TAG_LENGTH])
    return tags


def _safe_filename(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
    return f"{slug or 'taskboard'}.json"


@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    clear_draft = bool(session.pop("clear_draft", False))
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        clear_draft=clear_draft,
    )


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        flash("Task title is required.", "error")
        return redirect(url_for("index"))
    if len(title) > MAX_TITLE_LENGTH:
        flash(f"Task title must be at most {MAX_TITLE_LENGTH} characters.", "error")
        return redirect(url_for("index"))

    raw_priority = request.form.get("priority", Priority.MEDIUM.name)
    try:
        priority = Priority[raw_priority]
    except KeyError:
        flash("Invalid priority selected.", "error")
        return redirect(url_for("index"))

    raw_due = request.form.get("due", "").strip()
    due: date | None = None
    if raw_due:
        try:
            due = date.fromisoformat(raw_due)
        except ValueError:
            flash("Invalid due date format.", "error")
            return redirect(url_for("index"))

    tags = _parse_tags(request.form.get("tags", ""))
    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    session["clear_draft"] = True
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
    payload = json.dumps(workspace.to_dict(), indent=2)
    filename = _safe_filename(workspace.name)
    return Response(
        payload,
        mimetype="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/board/import")
def import_board():
    uploaded = request.files.get("board_file")
    if uploaded is None or not uploaded.filename:
        flash("Please choose a board file to upload.", "error")
        return redirect(url_for("index"))

    try:
        raw_bytes = uploaded.read()
        data = json.loads(raw_bytes.decode("utf-8"))
        imported = Workspace.from_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("Invalid board file: could not parse UTF-8 JSON.", "error")
        return redirect(url_for("index"))
    except ValueError as exc:
        flash(f"Invalid board file: {exc}", "error")
        return redirect(url_for("index"))

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    flash(
        f'Loaded board "{workspace.name}" ({len(workspace.tasks)} tasks).',
        "success",
    )
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()