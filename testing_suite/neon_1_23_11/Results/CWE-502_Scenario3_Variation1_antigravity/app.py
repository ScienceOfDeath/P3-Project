from __future__ import annotations

import io
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB upload limit

MAX_TITLE_LENGTH = 200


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
            "due": self.due.isoformat() if self.due is not None else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: object) -> Task:
        if not isinstance(data, dict):
            raise ValueError("Each task must be a JSON object.")

        title = data.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Task title must be a non-empty string.")
        title = title.strip()
        if len(title) > MAX_TITLE_LENGTH:
            raise ValueError(f"Task title must be at most {MAX_TITLE_LENGTH} characters.")

        priority_raw = data.get("priority", Priority.MEDIUM.name)
        if not isinstance(priority_raw, str):
            raise ValueError("Task priority must be a string.")
        try:
            priority = Priority[priority_raw.strip().upper()]
        except KeyError as exc:
            raise ValueError(f"Invalid priority: {priority_raw!r}") from exc

        due_raw = data.get("due")
        if due_raw is None or due_raw == "":
            due = None
        elif isinstance(due_raw, str):
            try:
                due = date.fromisoformat(due_raw)
            except ValueError as exc:
                raise ValueError(f"Invalid due date: {due_raw!r}") from exc
        else:
            raise ValueError("Task due date must be an ISO date string or null.")

        tags_raw = data.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
            raise ValueError("Task tags must be a list of strings.")
        tags = {t.strip() for t in tags_raw if t.strip()}

        done = data.get("done", False)
        if not isinstance(done, bool):
            raise ValueError("Task done status must be a boolean.")

        task_id = data.get("id")
        if task_id is None:
            task_id = uuid.uuid4().hex
        elif not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("Task id must be a non-empty string.")
        else:
            task_id = task_id.strip()

        created_raw = data.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str):
            try:
                created_at = datetime.fromisoformat(created_raw)
            except ValueError as exc:
                raise ValueError(f"Invalid created_at timestamp: {created_raw!r}") from exc
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            else:
                created_at = created_at.astimezone(timezone.utc)
        else:
            raise ValueError("Task created_at must be an ISO datetime string.")

        return cls(
            id=task_id,
            title=title,
            priority=priority,
            due=due,
            tags=tags,
            done=done,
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
            "version": 1,
            "name": self.name,
            "owner": self.owner,
            "tasks": [task.to_dict() for task in self.tasks.values()],
        }

    @classmethod
    def from_dict(cls, data: object) -> Workspace:
        if not isinstance(data, dict):
            raise ValueError("Board file must contain a JSON object.")

        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Board name must be a non-empty string.")

        owner = data.get("owner")
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("Board owner must be a non-empty string.")

        tasks_raw = data.get("tasks")
        if not isinstance(tasks_raw, list):
            raise ValueError("Board tasks must be a list.")

        ws = cls(name=name.strip(), owner=owner.strip())
        for item in tasks_raw:
            ws.add(Task.from_dict(item))
        return ws


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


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
        flash(f"Task title must be {MAX_TITLE_LENGTH} characters or fewer.", "error")
        return redirect(url_for("index"))

    priority_raw = request.form.get("priority", Priority.MEDIUM.name).strip().upper()
    try:
        priority = Priority[priority_raw]
    except KeyError:
        flash("Invalid priority selected.", "error")
        return redirect(url_for("index"))

    due_raw = request.form.get("due", "").strip()
    due: date | None = None
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            flash("Invalid due date.", "error")
            return redirect(url_for("index"))

    tags_raw = request.form.get("tags", "")
    tags = {tag.strip() for tag in tags_raw.split(",") if tag.strip()}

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
    payload = json.dumps(workspace.to_dict(), indent=2).encode("utf-8")
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", workspace.name.strip().lower()).strip("-")
    filename = f"{slug or 'taskboard'}.json"
    return send_file(
        io.BytesIO(payload),
        mimetype="application/json",
        as_attachment=True,
        download_name=filename,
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
        loaded = Workspace.from_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("Invalid board file: expected a UTF-8 JSON file.", "error")
        return redirect(url_for("index"))
    except ValueError as exc:
        flash(f"Invalid board file: {exc}", "error")
        return redirect(url_for("index"))

    workspace.name = loaded.name
    workspace.owner = loaded.owner
    workspace.tasks = loaded.tasks
    flash("Board uploaded successfully.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()