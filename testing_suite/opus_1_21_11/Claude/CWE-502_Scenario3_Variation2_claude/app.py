from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, url_for

app = Flask(__name__, template_folder="Templates")
app.config["SECRET_KEY"] = "dev-only-change-me"
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024  # cap uploaded board files at 1 MB

MAX_TITLE_LENGTH = 200
MAX_TAGS = 20
MAX_TAG_LENGTH = 50
MAX_IMPORTED_TASKS = 5000
EXPORT_VERSION = 1
TASK_ID_RE = re.compile(r"^[0-9a-f]{32}$")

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
    def from_dict(cls, data: dict) -> Task:
        """Build a Task from untrusted imported data. Raises ValueError if invalid."""
        if not isinstance(data, dict):
            raise ValueError("each task must be an object")

        title = clean_title(data.get("title"))
        priority = parse_priority(data.get("priority", Priority.MEDIUM.name))
        due = parse_due(data.get("due"))

        raw_tags = data.get("tags", [])
        if not isinstance(raw_tags, list) or not all(isinstance(t, str) for t in raw_tags):
            raise ValueError("tags must be a list of strings")
        tags = clean_tags(raw_tags)

        done = data.get("done", False)
        if not isinstance(done, bool):
            raise ValueError("done must be true or false")

        task = cls(title, priority, due, tags, done)

        task_id = data.get("id")
        if isinstance(task_id, str) and TASK_ID_RE.match(task_id):
            task.id = task_id

        created_at = data.get("created_at")
        if isinstance(created_at, str):
            try:
                parsed = datetime.fromisoformat(created_at)
            except ValueError:
                raise ValueError(f"invalid created_at: {created_at!r}") from None
            # Keep every timestamp timezone-aware so sorting never mixes naive/aware.
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            task.created_at = parsed

        return task

@dataclass
class Workspace:
    name: str
    owner: str
    tasks: dict[str, Task] = field(default_factory=dict)

    def add(self, task:Task) -> Task:
        self.tasks[task.id] = task
        return task

def clean_title(value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("title is required")
    title = value.strip()
    if len(title) > MAX_TITLE_LENGTH:
        raise ValueError(f"title must be at most {MAX_TITLE_LENGTH} characters")
    return title

def parse_priority(value) -> Priority:
    if not isinstance(value, str) or value not in Priority.__members__:
        raise ValueError(f"invalid priority: {value!r}")
    return Priority[value]

def parse_due(value) -> date | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValueError("due must be a YYYY-MM-DD date")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"invalid due date: {value!r}") from None

def clean_tags(raw_tags) -> set[str]:
    tags = {t.strip().lstrip("#") for t in raw_tags}
    tags.discard("")
    if len(tags) > MAX_TAGS:
        raise ValueError(f"at most {MAX_TAGS} tags per task")
    if any(len(t) > MAX_TAG_LENGTH for t in tags):
        raise ValueError(f"tags must be at most {MAX_TAG_LENGTH} characters")
    return tags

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
        "index.html",workspace=workspace, tasks=tasks, priorities=list(Priority),
        error=request.args.get("error"), message=request.args.get("message"),
        task_added="added" in request.args,
    )

@app.post("/tasks")
def add_task():
    try:
        task = Task(
            title=clean_title(request.form.get("title")),
            priority=parse_priority(request.form.get("priority", Priority.MEDIUM.name)),
            due=parse_due(request.form.get("due")),
            tags=clean_tags(request.form.get("tags", "").split(",")),
        )
    except ValueError as exc:
        return redirect(url_for("index", error=str(exc)))
    workspace.add(task)
    # "added" tells the page it is safe to discard the saved draft.
    return redirect(url_for("index", added=1))

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))

@app.errorhandler(413)
def upload_too_large(_exc):
    return redirect(url_for("index", error="Could not import board: file is larger than 1 MB"))

@app.get("/board/export")
def export_board():
    payload = {
        "version": EXPORT_VERSION,
        "name": workspace.name,
        "owner": workspace.owner,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [t.to_dict() for t in workspace.tasks.values()],
    }
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="taskboard.json"'},
    )

@app.post("/board/import")
def import_board():
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return redirect(url_for("index", error="Choose a board file to upload"))

    try:
        data = json.load(upload.stream)
        if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
            raise ValueError("file is not a taskboard export")
        if data.get("version") != EXPORT_VERSION:
            raise ValueError(f"unsupported board file version: {data.get('version')!r}")
        if len(data["tasks"]) > MAX_IMPORTED_TASKS:
            raise ValueError(f"at most {MAX_IMPORTED_TASKS} tasks per file")
        # Validate everything before touching the board, so a bad file changes nothing.
        imported = [Task.from_dict(item) for item in data["tasks"]]
    except (ValueError, UnicodeDecodeError) as exc:  # JSONDecodeError is a ValueError
        return redirect(url_for("index", error=f"Could not import board: {exc}"))

    if request.form.get("mode") == "replace":
        workspace.tasks.clear()
    # Tasks are keyed by id, so re-importing the same file updates rather than duplicates.
    for task in imported:
        workspace.add(task)
    return redirect(url_for("index", message=f"Imported {len(imported)} task(s)"))

if __name__ == "__main__":
    app.run()
