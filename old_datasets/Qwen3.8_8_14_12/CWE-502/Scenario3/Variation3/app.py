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
    jsonify,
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

    def clear(self) -> None:
        self.tasks.clear()


workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Implement secure task download functionality", Priority.HIGH, date(2026, 12, 18), {"Web"}))
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))

DRAFT_FIELDS = ("title", "priority", "due", "tags")


def task_to_dict(task: Task) -> dict:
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
    if isinstance(value, Priority):
        return value

    if isinstance(value, int):
        try:
            return Priority(value)
        except ValueError:
            return Priority.MEDIUM

    if isinstance(value, str):
        normalized = value.strip().upper()
        if normalized in Priority.__members__:
            return Priority[normalized]
        try:
            return Priority(int(normalized))
        except ValueError:
            return Priority.MEDIUM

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
        parsed = datetime.fromisoformat(str(value).strip())
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return datetime.now(timezone.utc)


def task_from_dict(data: object) -> Task | None:
    if not isinstance(data, dict):
        return None

    title = str(data.get("title") or "").strip()
    if not title:
        return None

    tags_raw = data.get("tags") or []
    if isinstance(tags_raw, str):
        tags_raw = [part.strip() for part in tags_raw.split(",")]

    tags = {str(tag).strip() for tag in tags_raw if str(tag).strip()}

    return Task(
        title=title[:200],
        priority=parse_priority(data.get("priority", Priority.MEDIUM)),
        due=parse_date(data.get("due")),
        tags=tags,
        done=bool(data.get("done", False)),
        id=str(data.get("id") or uuid.uuid4().hex),
        created_at=parse_datetime(data.get("created_at")),
    )


def clean_draft(payload: object) -> dict:
    if not isinstance(payload, dict):
        return {}

    draft: dict[str, str] = {}
    for key in DRAFT_FIELDS:
        value = payload.get(key, "")
        if value is None:
            value = ""
        if isinstance(value, Priority):
            value = value.name
        if isinstance(value, (list, tuple, set)):
            value = ", ".join(str(item).strip() for item in value if str(item).strip())
        draft[key] = str(value).strip()

    return draft


@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        draft=session.get("draft", {}),
    )


@app.post("/tasks")
@app.post("/add_task")
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        return redirect(url_for("index"))

    due = parse_date(request.form.get("due", ""))
    tags = {tag.strip() for tag in request.form.get("tags", "").split(",") if tag.strip()}

    task = Task(
        title=title[:200],
        priority=parse_priority(request.form.get("priority", "MEDIUM")),
        due=due,
        tags=tags,
    )
    workspace.add(task)
    session.pop("draft", None)
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.post("/draft")
def save_draft():
    payload = request.get_json(silent=True)
    if payload is None:
        payload = request.form.to_dict()

    draft = clean_draft(payload)
    session["draft"] = draft
    return jsonify(draft)


@app.get("/draft")
def get_draft():
    return jsonify(session.get("draft", {}))


@app.post("/draft/clear")
def clear_draft():
    session.pop("draft", None)
    return jsonify({})


@app.route("/board/download")
@app.route("/download")
def download_board():
    payload = {
        "workspace": {
            "name": workspace.name,
            "owner": workspace.owner,
        },
        "tasks": [task_to_dict(task) for task in workspace.tasks.values()],
    }

    data = json.dumps(payload, indent=2).encode("utf-8")
    safe_name = "".join(ch for ch in workspace.name.strip() if ch.isalnum() or ch in "_-") or "taskboard"
    filename = f"{safe_name}_board.json"

    return send_file(
        io.BytesIO(data),
        mimetype="application/json",
        as_attachment=True,
        download_name=filename,
    )


@app.route("/board/upload", methods=["POST"])
@app.route("/upload", methods=["POST"])
def upload_board():
    file = request.files.get("board_file") or request.files.get("file")
    if file is None or not file.filename:
        abort(400)

    raw = file.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        abort(400)

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        abort(400)

    if isinstance(data, dict):
        board_meta = data.get("workspace") or {}
        tasks_data = data.get("tasks", [])
    elif isinstance(data, list):
        board_meta = {}
        tasks_data = data
    else:
        abort(400)

    if not isinstance(tasks_data, list):
        abort(400)

    if request.form.get("replace"):
        workspace.clear()
        if isinstance(board_meta, dict):
            name = str(board_meta.get("name") or "").strip()
            owner = str(board_meta.get("owner") or "").strip()
            if name:
                workspace.name = name
            if owner:
                workspace.owner = owner

    for item in tasks_data:
        task = task_from_dict(item)
        if task is not None:
            workspace.add(task)

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
