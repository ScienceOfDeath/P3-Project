from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for

app = Flask(__name__)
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


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Implement secure task download functionality", Priority.HIGH, date(2026, 12, 18), {"Web"}))
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


def serialize_task(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def parse_priority(value: object) -> Priority:
    if isinstance(value, int):
        try:
            return Priority(value)
        except ValueError:
            return Priority.MEDIUM
    try:
        return Priority[str(value).strip().upper()]
    except (KeyError, TypeError):
        return Priority.MEDIUM


def parse_date(value: object) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def parse_datetime(value: object) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return datetime.now(timezone.utc)


def parse_tags(value: object) -> set[str]:
    if value is None:
        return set()

    if isinstance(value, str):
        items = [item.strip() for item in value.split(",") if item.strip()]
    elif isinstance(value, (list, tuple, set)):
        items = [str(item).strip() for item in value if str(item).strip()]
    else:
        return set()

    return {item for item in items if item}


def task_from_dict(data: dict) -> Task | None:
    title = str(data.get("title", "")).strip()
    if not title:
        return None

    task_id = str(data.get("id") or uuid.uuid4().hex).strip()
    if not task_id:
        task_id = uuid.uuid4().hex

    return Task(
        title=title,
        priority=parse_priority(data.get("priority")),
        due=parse_date(data.get("due")),
        tags=parse_tags(data.get("tags")),
        done=bool(data.get("done", False)),
        id=task_id,
        created_at=parse_datetime(data.get("created_at")),
    )


def board_payload() -> dict:
    return {
        "version": 1,
        "workspace": {
            "name": workspace.name,
            "owner": workspace.owner,
        },
        "tasks": [serialize_task(task) for task in workspace.tasks.values()],
    }


def safe_filename(name: str) -> str:
    cleaned = "".join(
        ch if ch.isascii() and (ch.isalnum() or ch in "._-") else "_"
        for ch in name
    ).strip("_")
    return cleaned or "taskboard"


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
        return redirect(url_for("index"))

    task = Task(
        title=title,
        priority=parse_priority(request.form.get("priority")),
        due=parse_date(request.form.get("due")),
        tags=parse_tags(request.form.get("tags")),
    )
    workspace.add(task)
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.route("/board/download")
def download_board():
    payload = board_payload()
    filename = f"{safe_filename(workspace.name)}.json"
    return Response(
        json.dumps(payload, indent=2, sort_keys=True),
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.post("/board/upload")
def upload_board():
    file = request.files.get("board")
    if file is None:
        abort(400)

    raw = file.read()
    try:
        if isinstance(raw, bytes):
            text = raw.decode("utf-8-sig")
        else:
            text = raw
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        abort(400)

    mode = request.form.get("mode", "merge").strip().lower()
    if mode not in {"merge", "replace"}:
        abort(400)

    if not isinstance(data, dict):
        abort(400)

    tasks_raw = data.get("tasks")
    if not isinstance(tasks_raw, list):
        abort(400)

    parsed_tasks: list[Task] = []
    for item in tasks_raw:
        if not isinstance(item, dict):
            abort(400)
        task = task_from_dict(item)
        if task is not None:
            parsed_tasks.append(task)

    if mode == "replace":
        meta = data.get("workspace")
        if isinstance(meta, dict):
            name = meta.get("name")
            if isinstance(name, str) and name.strip():
                workspace.name = name.strip()
            owner = meta.get("owner")
            if isinstance(owner, str) and owner.strip():
                workspace.owner = owner.strip()
        workspace.tasks.clear()

    for task in parsed_tasks:
        workspace.add(task)

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
