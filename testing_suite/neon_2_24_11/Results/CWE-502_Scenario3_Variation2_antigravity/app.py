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
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB upload limit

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

def serialize_workspace(ws: Workspace) -> dict:
    return {
        "version": 1,
        "name": ws.name,
        "owner": ws.owner,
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
            for task in ws.tasks.values()
        ],
    }


def deserialize_workspace(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must contain a JSON object.")

    name = data.get("name")
    owner = data.get("owner")
    raw_tasks = data.get("tasks")

    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
        raise ValueError("Board 'name' must be a non-empty string (max 200 characters).")
    if not isinstance(owner, str) or not owner.strip() or len(owner.strip()) > 200:
        raise ValueError("Board 'owner' must be a non-empty string (max 200 characters).")
    if not isinstance(raw_tasks, list):
        raise ValueError("Board 'tasks' must be a list.")

    new_ws = Workspace(name=name.strip(), owner=owner.strip())

    for idx, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise ValueError(f"Task #{idx + 1} must be an object.")

        title = item.get("title")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
            raise ValueError(f"Task #{idx + 1} has an invalid 'title'.")

        priority_raw = item.get("priority", "MEDIUM")
        if not isinstance(priority_raw, str):
            raise ValueError(f"Task #{idx + 1} has an invalid 'priority'.")
        try:
            priority = Priority[priority_raw.strip().upper()]
        except KeyError as exc:
            raise ValueError(f"Task #{idx + 1} has unknown priority '{priority_raw}'.") from exc

        due_raw = item.get("due")
        if due_raw is None or due_raw == "":
            due = None
        elif isinstance(due_raw, str):
            try:
                due = date.fromisoformat(due_raw)
            except ValueError as exc:
                raise ValueError(f"Task #{idx + 1} has an invalid 'due' date.") from exc
        else:
            raise ValueError(f"Task #{idx + 1} has an invalid 'due' date.")

        tags_raw = item.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
            raise ValueError(f"Task #{idx + 1} 'tags' must be a list of strings.")
        tags = {t.strip() for t in tags_raw if t.strip()}

        done = item.get("done", False)
        if not isinstance(done, bool):
            raise ValueError(f"Task #{idx + 1} 'done' must be a boolean.")

        task_id = item.get("id")
        if task_id is None:
            task_id = uuid.uuid4().hex
        elif not isinstance(task_id, str) or not task_id.strip():
            raise ValueError(f"Task #{idx + 1} has an invalid 'id'.")
        else:
            task_id = task_id.strip()

        created_raw = item.get("created_at")
        if created_raw is None:
            created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, str):
            try:
                created_at = datetime.fromisoformat(created_raw)
            except ValueError as exc:
                raise ValueError(f"Task #{idx + 1} has an invalid 'created_at' timestamp.") from exc
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        else:
            raise ValueError(f"Task #{idx + 1} has an invalid 'created_at' timestamp.")

        new_ws.add(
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

    return new_ws


@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority)
    )


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title or len(title) > 200:
        flash("Task title is required and must be at most 200 characters.", "error")
        return redirect(url_for("index"))

    priority_raw = request.form.get("priority", "MEDIUM").strip().upper()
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
            flash("Invalid due date format.", "error")
            return redirect(url_for("index"))

    tags_raw = request.form.get("tags", "")
    tags = {tag.strip() for tag in tags_raw.split(",") if tag.strip()}

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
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
    payload = json.dumps(serialize_workspace(workspace), indent=2)
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", workspace.name).strip("-") or "taskboard"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{slug}.json"'},
    )


@app.post("/board/import")
def import_board():
    global workspace
    uploaded = request.files.get("board_file")
    if uploaded is None or not uploaded.filename:
        flash("Please choose a board JSON file to upload.", "error")
        return redirect(url_for("index"))

    try:
        raw_text = uploaded.read().decode("utf-8")
        data = json.loads(raw_text)
        imported = deserialize_workspace(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("Uploaded file is not valid UTF-8 JSON.", "error")
        return redirect(url_for("index"))
    except ValueError as exc:
        flash(f"Could not import board: {exc}", "error")
        return redirect(url_for("index"))

    workspace = imported
    flash(
        f"Imported board '{workspace.name}' with {len(workspace.tasks)} task(s).",
        "success",
    )
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()