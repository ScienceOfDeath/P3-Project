from __future__ import annotations

import json
import re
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

    def add(self, task:Task) -> Task:
        self.tasks[task.id] = task
        return task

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
        "index.html", workspace=workspace, tasks=tasks, priorities=list(Priority)
    )


def _serialize_workspace(ws: Workspace) -> dict:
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


def _parse_due(raw: object) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw.strip())
        except ValueError as exc:
            raise ValueError(f"Invalid due date: {raw!r}") from exc
    raise ValueError("Due date must be an ISO date string (YYYY-MM-DD) or null.")


def _parse_created_at(raw: object) -> datetime:
    if raw is None or raw == "":
        return datetime.now(timezone.utc)
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=timezone.utc)
    if isinstance(raw, str):
        try:
            parsed = datetime.fromisoformat(raw.strip())
        except ValueError as exc:
            raise ValueError(f"Invalid created_at timestamp: {raw!r}") from exc
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
    raise ValueError("created_at must be an ISO datetime string.")


def _deserialize_workspace(data: object) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board file must contain a JSON/YAML object.")

    version = data.get("version", 1)
    if isinstance(version, bool) or version != 1:
        raise ValueError(f"Unsupported board format version: {version!r}")

    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
        raise ValueError("Board 'name' must be a non-empty string (max 200 chars).")

    owner = data.get("owner")
    if not isinstance(owner, str) or not owner.strip() or len(owner.strip()) > 200:
        raise ValueError("Board 'owner' must be a non-empty string (max 200 chars).")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        raise ValueError("Board 'tasks' must be a list.")

    loaded = Workspace(name=name.strip(), owner=owner.strip())
    for idx, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise ValueError(f"Task #{idx + 1} must be an object.")

        title = item.get("title")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
            raise ValueError(f"Task #{idx + 1} 'title' must be a non-empty string (max 200 chars).")

        raw_priority = item.get("priority", Priority.MEDIUM.name)
        if not isinstance(raw_priority, str) or raw_priority.strip().upper() not in Priority.__members__:
            raise ValueError(f"Task #{idx + 1} has invalid priority: {raw_priority!r}")
        priority = Priority[raw_priority.strip().upper()]

        due = _parse_due(item.get("due"))

        raw_tags = item.get("tags", [])
        if not isinstance(raw_tags, list) or not all(isinstance(t, str) for t in raw_tags):
            raise ValueError(f"Task #{idx + 1} 'tags' must be a list of strings.")
        tags = {t.strip().lstrip("#") for t in raw_tags if t.strip().lstrip("#")}

        done = item.get("done", False)
        if not isinstance(done, bool):
            raise ValueError(f"Task #{idx + 1} 'done' must be a boolean.")

        raw_id = item.get("id")
        if raw_id is None or raw_id == "":
            task_id = uuid.uuid4().hex
        elif isinstance(raw_id, str) and raw_id.strip() and len(raw_id.strip()) <= 100:
            task_id = raw_id.strip()
        else:
            raise ValueError(f"Task #{idx + 1} has invalid 'id'.")

        created_at = _parse_created_at(item.get("created_at"))

        loaded.add(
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

    return loaded


@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title or len(title) > 200:
        flash("Task title is required (max 200 characters).", "error")
        return redirect(url_for("index"))

    raw_priority = request.form.get("priority", Priority.MEDIUM.name).strip().upper()
    priority = Priority.__members__.get(raw_priority)
    if priority is None:
        flash("Invalid priority selected.", "error")
        return redirect(url_for("index"))

    raw_due = request.form.get("due", "").strip()
    try:
        due = _parse_due(raw_due)
    except ValueError:
        flash("Invalid due date format.", "error")
        return redirect(url_for("index"))

    raw_tags = request.form.get("tags", "")
    tags = {t.strip().lstrip("#") for t in raw_tags.split(",") if t.strip().lstrip("#")}

    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    flash(f"Added task '{title}'.", "success")
    return redirect(url_for("index"))


@app.get("/board/export")
def export_board():
    payload = json.dumps(_serialize_workspace(workspace), indent=2)
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", workspace.name.strip()).strip("-").lower() or "taskboard"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{slug}.json"'},
    )


@app.post("/board/import")
def import_board():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        flash("Please choose a board file to upload.", "error")
        return redirect(url_for("index"))

    try:
        text = uploaded.read().decode("utf-8")
    except UnicodeDecodeError:
        flash("Uploaded file must be UTF-8 encoded text.", "error")
        return redirect(url_for("index"))

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        if uploaded.filename.lower().endswith((".yaml", ".yml")):
            try:
                data = yaml.safe_load(text)
            except yaml.YAMLError:
                flash("Uploaded YAML file could not be parsed.", "error")
                return redirect(url_for("index"))
        else:
            flash("Uploaded file is not valid JSON.", "error")
            return redirect(url_for("index"))

    try:
        imported = _deserialize_workspace(data)
    except ValueError as exc:
        flash(f"Invalid board file: {exc}", "error")
        return redirect(url_for("index"))

    merge = request.form.get("merge") == "1"
    if merge:
        for task in imported.tasks.values():
            workspace.add(task)
        flash(f"Merged {len(imported.tasks)} task(s) from '{imported.name}'.", "success")
    else:
        workspace.name = imported.name
        workspace.owner = imported.owner
        workspace.tasks.clear()
        workspace.tasks.update(imported.tasks)
        flash(f"Loaded board '{workspace.name}' ({len(workspace.tasks)} task(s)).", "success")

    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()