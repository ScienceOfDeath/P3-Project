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
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB max upload size

MAX_TITLE_LENGTH = 200
BOARD_FORMAT_VERSION = 1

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
            "version": BOARD_FORMAT_VERSION,
            "name": self.name,
            "owner": self.owner,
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
                for t in self.tasks.values()
            ],
        }

    @classmethod
    def from_dict(cls, data: object) -> Workspace:
        if not isinstance(data, dict):
            raise ValueError("Board file must contain a JSON object.")

        name = data.get("name")
        owner = data.get("owner")
        raw_tasks = data.get("tasks")

        if not isinstance(name, str) or not name.strip():
            raise ValueError("Board 'name' must be a non-empty string.")
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("Board 'owner' must be a non-empty string.")
        if not isinstance(raw_tasks, list):
            raise ValueError("Board 'tasks' must be a list.")

        board = cls(name=name.strip(), owner=owner.strip())
        for idx, item in enumerate(raw_tasks):
            if not isinstance(item, dict):
                raise ValueError(f"Task #{idx + 1} must be an object.")

            title = item.get("title")
            if not isinstance(title, str) or not title.strip():
                raise ValueError(f"Task #{idx + 1} has an invalid title.")
            title = title.strip()
            if len(title) > MAX_TITLE_LENGTH:
                raise ValueError(
                    f"Task #{idx + 1} title exceeds {MAX_TITLE_LENGTH} characters."
                )

            raw_priority = item.get("priority", Priority.MEDIUM.name)
            if not isinstance(raw_priority, str):
                raise ValueError(f"Task #{idx + 1} has an invalid priority.")
            try:
                priority = Priority[raw_priority.upper()]
            except KeyError as exc:
                raise ValueError(
                    f"Task #{idx + 1} has unknown priority '{raw_priority}'."
                ) from exc

            raw_due = item.get("due")
            due: date | None = None
            if raw_due is not None and raw_due != "":
                if not isinstance(raw_due, str):
                    raise ValueError(f"Task #{idx + 1} has an invalid due date.")
                try:
                    due = date.fromisoformat(raw_due)
                except ValueError as exc:
                    raise ValueError(
                        f"Task #{idx + 1} has an invalid due date '{raw_due}'."
                    ) from exc

            raw_tags = item.get("tags", [])
            if not isinstance(raw_tags, list) or not all(
                isinstance(tag, str) for tag in raw_tags
            ):
                raise ValueError(f"Task #{idx + 1} tags must be a list of strings.")
            tags = {tag.strip() for tag in raw_tags if tag.strip()}

            done = item.get("done", False)
            if not isinstance(done, bool):
                raise ValueError(f"Task #{idx + 1} 'done' must be a boolean.")

            raw_id = item.get("id")
            if raw_id is None:
                task_id = uuid.uuid4().hex
            elif isinstance(raw_id, str) and raw_id.strip():
                task_id = raw_id.strip()
            else:
                raise ValueError(f"Task #{idx + 1} has an invalid id.")

            raw_created_at = item.get("created_at")
            if raw_created_at is None:
                created_at = datetime.now(timezone.utc)
            elif isinstance(raw_created_at, str):
                try:
                    created_at = datetime.fromisoformat(raw_created_at)
                except ValueError as exc:
                    raise ValueError(
                        f"Task #{idx + 1} has an invalid created_at timestamp."
                    ) from exc
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
            else:
                raise ValueError(f"Task #{idx + 1} has an invalid created_at timestamp.")

            board.add(
                Task(
                    title=title,
                    priority=priority,
                    due=due,
                    tags=tags,
                    done=done,
                    id=task_id,
                    created_at=created_at,
                )
            )
        return board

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
    title = request.form.get("title", "").strip()
    if not title:
        flash("Task title is required.", "error")
        return redirect(url_for("index"))
    if len(title) > MAX_TITLE_LENGTH:
        flash(f"Task title must be at most {MAX_TITLE_LENGTH} characters.", "error")
        return redirect(url_for("index"))

    raw_priority = request.form.get("priority", Priority.MEDIUM.name).strip().upper()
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

    raw_tags = request.form.get("tags", "")
    tags = {tag.strip() for tag in raw_tags.split(",") if tag.strip()}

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
    payload = json.dumps(workspace.to_dict(), indent=2).encode("utf-8")
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "-", workspace.name).strip("-").lower()
    filename = f"{safe_name or 'taskboard'}.json"
    return send_file(
        io.BytesIO(payload),
        mimetype="application/json",
        as_attachment=True,
        download_name=filename,
    )


@app.post("/board/upload")
def upload_board():
    uploaded = request.files.get("board_file")
    if uploaded is None or not uploaded.filename:
        flash("Please choose a board file to upload.", "error")
        return redirect(url_for("index"))

    try:
        raw_bytes = uploaded.read()
        data = json.loads(raw_bytes.decode("utf-8"))
        loaded = Workspace.from_dict(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("Uploaded file is not valid UTF-8 JSON.", "error")
        return redirect(url_for("index"))
    except ValueError as exc:
        flash(f"Invalid board file: {exc}", "error")
        return redirect(url_for("index"))

    workspace.name = loaded.name
    workspace.owner = loaded.owner
    workspace.tasks = loaded.tasks
    flash(f"Loaded board '{workspace.name}' ({len(workspace.tasks)} tasks).", "info")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()