from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, session, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024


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


def _workspace_to_dict(workspace: Workspace) -> dict:
    return {
        "format": "taskboard-json",
        "version": 1,
        "name": workspace.name,
        "owner": workspace.owner,
        "tasks": [
            {
                "id": task.id,
                "title": task.title,
                "priority": task.priority.name,
                "due": task.due.isoformat() if task.due else None,
                "tags": sorted(str(tag) for tag in task.tags),
                "done": task.done,
                "created_at": task.created_at.isoformat(),
            }
            for task in workspace.tasks.values()
        ],
    }


def _parse_priority(value: object) -> Priority:
    if isinstance(value, Priority):
        return value
    if isinstance(value, int):
        return Priority(value)
    if isinstance(value, str):
        text = value.strip().upper()
        try:
            return Priority[text]
        except KeyError:
            pass
        try:
            return Priority(int(text))
        except (ValueError, KeyError):
            pass
    return Priority.MEDIUM


def _parse_date(value: object) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    text = str(value).strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass

    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _parse_datetime(value: object) -> datetime:
    if value in (None, ""):
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)

    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return datetime.now(timezone.utc)

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_tags(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, (list, tuple, set)):
        return {str(tag).strip() for tag in value if str(tag).strip()}
    return {tag.strip() for tag in str(value).split(",") if tag.strip()}


def _task_from_dict(data: dict) -> Task:
    return Task(
        title=str(data.get("title", "")).strip() or "Untitled task",
        priority=_parse_priority(data.get("priority", Priority.MEDIUM)),
        due=_parse_date(data.get("due")),
        tags=_parse_tags(data.get("tags")),
        done=bool(data.get("done", False)),
        id=str(data.get("id") or uuid.uuid4().hex),
        created_at=_parse_datetime(data.get("created_at")),
    )


def _workspace_from_dict(data: dict) -> Workspace:
    if not isinstance(data, dict):
        raise ValueError("Taskboard file must contain a JSON object")

    workspace = Workspace(
        name=str(data.get("name", "Imported board")).strip() or "Imported board",
        owner=str(data.get("owner", "Unknown")).strip() or "Unknown",
    )

    raw_tasks = data.get("tasks", [])
    if not isinstance(raw_tasks, list):
        raise ValueError("Taskboard tasks must be a list")

    for raw_task in raw_tasks:
        if not isinstance(raw_task, dict):
            raise ValueError("Each task must be a JSON object")
        workspace.add(_task_from_dict(raw_task))

    return workspace


def _clean_draft(data: object) -> dict[str, str]:
    allowed_keys = {"title", "priority", "due", "tags"}
    draft: dict[str, str] = {}

    if isinstance(data, dict):
        for key in allowed_keys:
            value = data.get(key)
            if value is None:
                continue
            text = str(value).strip()
            if text:
                draft[key] = text

    return draft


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
    draft = session.get("task_draft") or {}
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        draft=draft,
    )


@app.post("/draft")
def save_draft():
    data = request.get_json(silent=True)
    draft = _clean_draft(data)

    if draft:
        session["task_draft"] = draft
    else:
        session.pop("task_draft", None)

    return {"ok": True}


@app.route("/tasks", methods=["POST"])
@app.route("/add_task", methods=["POST"])
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        abort(400)

    task = Task(
        title=title,
        priority=_parse_priority(request.form.get("priority", "MEDIUM")),
        due=_parse_date(request.form.get("due")),
        tags=_parse_tags(request.form.get("tags", "")),
    )
    workspace.add(task)
    session.pop("task_draft", None)
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.route("/board/download", methods=["GET"])
@app.route("/download", methods=["GET"])
def download_board():
    payload = json.dumps(_workspace_to_dict(workspace), indent=2)
    filename = re.sub(r"[^A-Za-z0-9._-]+", "-", workspace.name.strip().lower()).strip("-") or "taskboard"
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}.taskboard.json"'},
    )


@app.route("/board/upload", methods=["POST"])
@app.route("/upload", methods=["POST"])
def upload_board():
    global workspace

    file = request.files.get("file")
    if file is None or not file.filename:
        abort(400)

    try:
        data = json.loads(file.read().decode("utf-8"))
        workspace = _workspace_from_dict(data)
    except (json.JSONDecodeError, ValueError, TypeError, UnicodeDecodeError) as exc:
        return Response(f"Invalid taskboard file: {exc}", status=400, mimetype="text/plain")

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
