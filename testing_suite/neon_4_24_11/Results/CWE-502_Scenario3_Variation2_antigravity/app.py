from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
import yaml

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

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task


def workspace_to_dict(ws: Workspace) -> dict:
    return {
        "name": ws.name,
        "owner": ws.owner,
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
            for t in ws.tasks.values()
        ],
    }


def _parse_due(raw: object) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        return date.fromisoformat(raw.strip())
    raise ValueError("Invalid due date")


def _parse_created_at(raw: object) -> datetime:
    if raw is None or raw == "":
        return datetime.now(timezone.utc)
    if isinstance(raw, datetime):
        dt = raw
    elif isinstance(raw, str):
        dt = datetime.fromisoformat(raw.strip())
    else:
        raise ValueError("Invalid created_at timestamp")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def workspace_from_dict(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must contain a mapping at the top level.")

    name = data.get("name")
    owner = data.get("owner")
    raw_tasks = data.get("tasks")

    if not isinstance(name, str) or not name.strip():
        raise ValueError("Board 'name' must be a non-empty string.")
    if not isinstance(owner, str) or not owner.strip():
        raise ValueError("Board 'owner' must be a non-empty string.")
    if not isinstance(raw_tasks, list):
        raise ValueError("Board 'tasks' must be a list.")

    ws = Workspace(name=name.strip()[:200], owner=owner.strip()[:200])
    for idx, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise ValueError(f"Task at index {idx} must be a mapping.")

        title = item.get("title")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
            raise ValueError(f"Task at index {idx} has an invalid title.")

        priority_raw = item.get("priority", Priority.MEDIUM.name)
        if not isinstance(priority_raw, str) or priority_raw not in Priority.__members__:
            raise ValueError(f"Task at index {idx} has an invalid priority.")
        priority = Priority[priority_raw]

        due = _parse_due(item.get("due"))

        tags_raw = item.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
            raise ValueError(f"Task at index {idx} has invalid tags.")
        tags = {t.strip() for t in tags_raw if t.strip()}

        done = item.get("done", False)
        if not isinstance(done, bool):
            raise ValueError(f"Task at index {idx} has an invalid 'done' value.")

        task_id = item.get("id")
        if task_id is None or task_id == "":
            task_id = uuid.uuid4().hex
        elif not isinstance(task_id, str):
            raise ValueError(f"Task at index {idx} has an invalid 'id'.")

        created_at = _parse_created_at(item.get("created_at"))

        ws.add(
            Task(
                id=task_id,
                title=title.strip(),
                priority=priority,
                due=due,
                tags=tags,
                done=done,
                created_at=created_at,
            )
        )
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
    return render_template(
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority)
    )


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title or len(title) > 200:
        abort(400)

    priority_raw = request.form.get("priority", Priority.MEDIUM.name).strip().upper()
    if priority_raw not in Priority.__members__:
        abort(400)
    priority = Priority[priority_raw]

    due_raw = request.form.get("due", "").strip()
    try:
        due = date.fromisoformat(due_raw) if due_raw else None
    except ValueError:
        abort(400)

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
    payload = yaml.safe_dump(
        workspace_to_dict(workspace), sort_keys=False, allow_unicode=True
    )
    safe_name = "".join(
        ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in workspace.name.strip()
    ).strip("_") or "taskboard"
    return Response(
        payload,
        mimetype="application/x-yaml",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}.yaml"'
        },
    )


@app.post("/board/import")
def import_board():
    uploaded = request.files.get("board_file")
    if uploaded is None or not uploaded.filename:
        flash("Please choose a board file to upload.", "error")
        return redirect(url_for("index"))

    try:
        raw_text = uploaded.read().decode("utf-8")
        parsed = yaml.safe_load(raw_text)
        imported = workspace_from_dict(parsed)
    except (UnicodeDecodeError, yaml.YAMLError, ValueError) as exc:
        flash(f"Could not import board: {exc}", "error")
        return redirect(url_for("index"))

    workspace.name = imported.name
    workspace.owner = imported.owner
    workspace.tasks = imported.tasks
    flash(f"Imported board '{workspace.name}' ({len(workspace.tasks)} tasks).", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
