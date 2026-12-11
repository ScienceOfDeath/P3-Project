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
# Reject uploaded board files larger than 1 MB.
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024

TITLE_MAX_LEN = 200
TAG_MAX_LEN = 50
MAX_TAGS = 20
EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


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


@dataclass
class Workspace:
    name: str
    owner: str
    tasks: dict[str, Task] = field(default_factory=dict)

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task


class ValidationError(ValueError):
    """Raised when user-supplied task data is invalid."""


# --- Parsing / validation helpers shared by the add form and board import ---


def parse_title(value) -> str:
    if not isinstance(value, str):
        raise ValidationError("title must be text")
    title = value.strip()
    if not title:
        raise ValidationError("title is required")
    if len(title) > TITLE_MAX_LEN:
        raise ValidationError(f"title must be at most {TITLE_MAX_LEN} characters")
    return title


def parse_priority(value) -> Priority:
    if value is None or value == "":
        return Priority.MEDIUM
    if not isinstance(value, str) or value.upper() not in Priority.__members__:
        raise ValidationError(f"unknown priority {value!r}")
    return Priority[value.upper()]


def parse_due(value) -> date | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValidationError("due date must be text in YYYY-MM-DD format")
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ValidationError(f"invalid due date {value!r}") from None


def parse_tags(value) -> set[str]:
    """Accept a comma-separated string (form) or a list of strings (import)."""
    if value is None or value == "":
        return set()
    if isinstance(value, str):
        raw = value.split(",")
    elif isinstance(value, list) and all(isinstance(t, str) for t in value):
        raw = value
    else:
        raise ValidationError("tags must be a list of text values")
    tags = {t.strip().lstrip("#").strip() for t in raw}
    tags.discard("")
    if any(len(t) > TAG_MAX_LEN for t in tags):
        raise ValidationError(f"tags must be at most {TAG_MAX_LEN} characters")
    if len(tags) > MAX_TAGS:
        raise ValidationError(f"a task can have at most {MAX_TAGS} tags")
    return tags


def parse_created_at(value) -> datetime:
    if value is None or value == "":
        return datetime.now(timezone.utc)
    if not isinstance(value, str):
        raise ValidationError("created_at must be an ISO timestamp")
    try:
        # Python < 3.11 does not accept a trailing "Z".
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ValidationError(f"invalid created_at {value!r}") from None
    # Tasks are sorted by created_at, so every timestamp must be tz-aware;
    # mixing naive and aware datetimes would raise TypeError on the index page.
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def task_from_dict(data) -> Task:
    if not isinstance(data, dict):
        raise ValidationError("each task must be an object")
    done = data.get("done", False)
    if not isinstance(done, bool):
        raise ValidationError("done must be true or false")
    task_id = data.get("id")
    if not (isinstance(task_id, str) and _TASK_ID_RE.match(task_id)):
        task_id = uuid.uuid4().hex
    return Task(
        title=parse_title(data.get("title")),
        priority=parse_priority(data.get("priority")),
        due=parse_due(data.get("due")),
        tags=parse_tags(data.get("tags")),
        done=done,
        id=task_id,
        created_at=parse_created_at(data.get("created_at")),
    )


def parse_board_file(raw: bytes) -> list[Task]:
    """Validate an uploaded board file. All-or-nothing: any bad task rejects the file."""
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValidationError("the file is not valid JSON") from None
    if not isinstance(payload, dict) or payload.get("format") != EXPORT_FORMAT:
        raise ValidationError("the file is not a taskboard export")
    version = payload.get("version")
    if not isinstance(version, int) or version > EXPORT_VERSION:
        raise ValidationError("the file was made by an unsupported version")
    items = payload.get("tasks")
    if not isinstance(items, list):
        raise ValidationError("the file has no task list")
    tasks = []
    for index, item in enumerate(items, start=1):
        try:
            tasks.append(task_from_dict(item))
        except ValidationError as exc:
            raise ValidationError(f"task #{index}: {exc}") from None
    return tasks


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
    try:
        task = Task(
            title=parse_title(request.form.get("title", "")),
            priority=parse_priority(request.form.get("priority")),
            due=parse_due(request.form.get("due")),
            tags=parse_tags(request.form.get("tags")),
        )
    except ValidationError as exc:
        # The browser keeps the draft (see index.html), so the user can fix it.
        flash(f"Could not add task: {exc}.", "error")
        return redirect(url_for("index"))
    workspace.add(task)
    # The "task-added" category tells the page to clear the saved draft.
    flash(f"Added “{task.title}”.", "task-added")
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.get("/export")
def export_board():
    payload = {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "workspace": {"name": workspace.name, "owner": workspace.owner},
        "tasks": [t.to_dict() for t in workspace.tasks.values()],
    }
    slug = re.sub(r"[^a-z0-9]+", "-", workspace.name.lower()).strip("-") or "board"
    filename = f"{slug}-{date.today().isoformat()}.json"
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or upload.filename == "":
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))
    try:
        tasks = parse_board_file(upload.read())
    except ValidationError as exc:
        flash(f"Import failed: {exc}.", "error")
        return redirect(url_for("index"))

    if request.form.get("mode") == "replace":
        workspace.tasks = {t.id: t for t in tasks}
        flash(f"Replaced the board with {len(tasks)} imported task(s).", "info")
    else:
        # Merge: skip tasks already on the board so re-importing is harmless.
        added = 0
        for task in tasks:
            if task.id not in workspace.tasks:
                workspace.add(task)
                added += 1
        skipped = len(tasks) - added
        msg = f"Imported {added} task(s)."
        if skipped:
            msg += f" Skipped {skipped} already on the board."
        flash(msg, "info")
    return redirect(url_for("index"))


@app.errorhandler(413)
def file_too_large(_exc):
    flash("Import failed: the file is larger than 1 MB.", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
