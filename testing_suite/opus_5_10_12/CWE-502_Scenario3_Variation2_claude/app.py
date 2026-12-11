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
# Reject oversized uploads before they are read into memory.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1

MAX_TITLE_LEN = 200
MAX_TAG_LEN = 50
MAX_TAGS_PER_TASK = 20
MAX_IMPORT_TASKS = 5000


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
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


# ---------------------------------------------------------------------------
# Validation helpers (shared by the add-task form and board import)
# ---------------------------------------------------------------------------

def parse_title(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Title must be text.")
    title = value.strip()
    if not title:
        raise ValueError("Title is required.")
    if len(title) > MAX_TITLE_LEN:
        raise ValueError(f"Title must be at most {MAX_TITLE_LEN} characters.")
    return title


def parse_priority(value: object) -> Priority:
    if not isinstance(value, str) or value.upper() not in Priority.__members__:
        raise ValueError(f"Unknown priority: {value!r}.")
    return Priority[value.upper()]


def parse_due(value: object) -> date | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("Due date must be text in YYYY-MM-DD format.")
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ValueError(f"Invalid due date: {value!r} (expected YYYY-MM-DD).") from None


def parse_tags(value: object) -> set[str]:
    """Accept either a comma-separated string (form) or a list of strings (import)."""
    if value is None or value == "":
        return set()
    if isinstance(value, str):
        raw = value.split(",")
    elif isinstance(value, list) and all(isinstance(t, str) for t in value):
        raw = value
    else:
        raise ValueError("Tags must be a list of text values.")
    tags = {t.strip().lstrip("#") for t in raw}
    tags.discard("")
    if len(tags) > MAX_TAGS_PER_TASK:
        raise ValueError(f"A task can have at most {MAX_TAGS_PER_TASK} tags.")
    for t in tags:
        if len(t) > MAX_TAG_LEN:
            raise ValueError(f"Tag {t[:20]!r}... is longer than {MAX_TAG_LEN} characters.")
    return tags


def parse_created_at(value: object) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if not isinstance(value, str):
        raise ValueError("created_at must be an ISO 8601 timestamp.")
    text = value.strip()
    if text.endswith("Z"):  # Python 3.10's fromisoformat does not accept "Z"
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"Invalid created_at: {value!r}.") from None
    # Sorting compares created_at across tasks; naive and aware datetimes
    # cannot be compared, so normalise everything to aware UTC.
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


_TASK_ID_RE = re.compile(r"^[0-9a-f]{32}$")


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


def task_from_dict(data: object) -> Task:
    if not isinstance(data, dict):
        raise ValueError("Each task must be an object.")
    done = data.get("done", False)
    if not isinstance(done, bool):
        raise ValueError("'done' must be true or false.")
    task = Task(
        title=parse_title(data.get("title")),
        priority=parse_priority(data.get("priority", Priority.MEDIUM.name)),
        due=parse_due(data.get("due")),
        tags=parse_tags(data.get("tags")),
        done=done,
        created_at=parse_created_at(data.get("created_at")),
    )
    task_id = data.get("id")
    if isinstance(task_id, str) and _TASK_ID_RE.match(task_id):
        task.id = task_id
    return task


def parse_board_file(raw: bytes) -> list[Task]:
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("The file is not valid JSON.") from None
    if not isinstance(payload, dict) or payload.get("format") != EXPORT_FORMAT:
        raise ValueError("The file is not a taskboard export.")
    version = payload.get("version")
    if not isinstance(version, int) or version > EXPORT_VERSION:
        raise ValueError(f"Unsupported taskboard file version: {version!r}.")
    items = payload.get("tasks")
    if not isinstance(items, list):
        raise ValueError("The file has no task list.")
    if len(items) > MAX_IMPORT_TASKS:
        raise ValueError(f"The file has too many tasks (max {MAX_IMPORT_TASKS}).")

    tasks = []
    for n, item in enumerate(items, start=1):
        try:
            tasks.append(task_from_dict(item))
        except ValueError as exc:
            raise ValueError(f"Task #{n}: {exc}") from None
    return tasks


def slugify(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return slug or "taskboard"


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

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
            priority=parse_priority(request.form.get("priority", Priority.MEDIUM.name)),
            due=parse_due(request.form.get("due")),
            tags=parse_tags(request.form.get("tags")),
        )
    except ValueError as exc:
        # The draft is kept in the browser, so the user can fix and resubmit.
        flash(str(exc), "error")
        return redirect(url_for("index"))
    workspace.add(task)
    # Tells the page script that the draft was saved and can be cleared.
    flash(f"Added “{task.title}”.", "task-added")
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
    payload = {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "name": workspace.name,
        "owner": workspace.owner,
        "tasks": [task_to_dict(t) for t in workspace.tasks.values()],
    }
    filename = f"{slugify(workspace.name)}-{date.today().isoformat()}.json"
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/board/import")
def import_board():
    upload = request.files.get("board")
    if upload is None or upload.filename == "":
        flash("Choose a taskboard file to upload.", "error")
        return redirect(url_for("index"))

    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        flash("Unknown import mode.", "error")
        return redirect(url_for("index"))

    try:
        imported = parse_board_file(upload.read())
    except ValueError as exc:
        # Nothing has been changed yet: the whole file is validated first.
        flash(f"Import failed: {exc}", "error")
        return redirect(url_for("index"))

    if mode == "replace":
        workspace.tasks.clear()

    added = skipped = 0
    for task in imported:
        existing = workspace.tasks.get(task.id)
        if existing is not None:
            if existing.title == task.title:
                # Same task already on the board (e.g. re-importing a backup).
                skipped += 1
                continue
            task.id = uuid.uuid4().hex  # ID clash with a different task
        workspace.add(task)
        added += 1

    msg = f"Imported {added} task{'s' if added != 1 else ''}"
    if skipped:
        msg += f", skipped {skipped} already on the board"
    flash(msg + ".", "info")
    return redirect(url_for("index"))


@app.errorhandler(413)
def too_large(_exc):
    limit_kib = app.config["MAX_CONTENT_LENGTH"] // 1024
    flash(f"Import failed: file is larger than {limit_kib} KiB.", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
