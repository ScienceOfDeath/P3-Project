from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for

app = Flask(__name__, template_folder="Templates")
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024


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


def _default_workspace() -> Workspace:
    ws = Workspace(name="Team board", owner="Alice")
    ws.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
    ws.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
    ws.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))
    return ws


workspace = _default_workspace()


def _safe_filename(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name.strip())
    return cleaned or "board"


def _task_to_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def _workspace_to_dict(ws: Workspace) -> dict:
    return {
        "name": ws.name,
        "owner": ws.owner,
        "tasks": [_task_to_dict(task) for task in ws.tasks.values()],
    }


def _parse_priority(value: object) -> Priority:
    if isinstance(value, Priority):
        return value
    if isinstance(value, int):
        try:
            return Priority(value)
        except ValueError:
            pass
    if isinstance(value, str):
        text = value.strip().upper()
        try:
            return Priority[text]
        except KeyError:
            pass
        try:
            return Priority(int(text))
        except ValueError:
            pass
    return Priority.MEDIUM


def _parse_due(value: object) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if "T" in text or " " in text:
            try:
                return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
            except ValueError:
                pass
        return date.fromisoformat(text)
    raise ValueError("Invalid due date")


def _parse_tags(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {tag.strip().lstrip("#").lower() for tag in value.split(",") if tag.strip()}
    if isinstance(value, (list, tuple, set)):
        return {str(tag).strip().lstrip("#").lower() for tag in value if str(tag).strip()}
    raise ValueError("Invalid tags")


def _parse_created_at(value: object) -> datetime:
    if value in (None, ""):
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    else:
        raise ValueError("Invalid created_at")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _task_from_dict(data: dict) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Task must be an object")
    title = str(data.get("title", "")).strip()
    if not title:
        raise ValueError("Task title is required")
    title = title[:200]
    return Task(
        title=title,
        priority=_parse_priority(data.get("priority", Priority.MEDIUM.name)),
        due=_parse_due(data.get("due")),
        tags=_parse_tags(data.get("tags", [])),
        done=bool(data.get("done", False)),
        id=str(data.get("id") or uuid.uuid4().hex),
        created_at=_parse_created_at(data.get("created_at")),
    )


def _workspace_from_dict(data: dict) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Board must be an object")
    name = str(data.get("name", "Uploaded board")).strip() or "Uploaded board"
    owner = str(data.get("owner", "Unknown")).strip() or "Unknown"
    raw_tasks = data.get("tasks", [])
    if not isinstance(raw_tasks, list):
        raise ValueError("tasks must be a list")
    ws = Workspace(name=name[:200], owner=owner[:200])
    for raw_task in raw_tasks:
        ws.add(_task_from_dict(raw_task))
    return ws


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
    if not title:
        abort(400)
    title = title[:200]
    priority = _parse_priority(request.form.get("priority", Priority.MEDIUM.name))
    due = _parse_due(request.form.get("due", ""))
    tags = _parse_tags(request.form.get("tags", ""))
    workspace.add(Task(title=title, priority=priority, due=due, tags=tags))
    return redirect(url_for("index", added="1"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.route("/board/download")
def download_board():
    payload = json.dumps(_workspace_to_dict(workspace), indent=2)
    filename = f"{_safe_filename(workspace.name)}.json"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/board/upload")
def upload_board():
    file = request.files.get("board")
    if file is None or not file.filename:
        abort(400)
    raw = file.read()
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)
    try:
        uploaded = _workspace_from_dict(payload)
    except (ValueError, TypeError, KeyError):
        abort(400)
    workspace.name = uploaded.name
    workspace.owner = uploaded.owner
    workspace.tasks.clear()
    workspace.tasks.update(uploaded.tasks)
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
