from __future__ import annotations

import io
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"
# Reject uploads larger than 1 MB before they reach the import code.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

MAX_TITLE_LEN = 200
MAX_TAGS = 20
MAX_TAG_LEN = 50
MAX_IMPORT_TASKS = 5000

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1
_TASK_ID_RE = re.compile(r"[0-9a-f]{32}")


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


# --- Validation ---------------------------------------------------------------
# These are shared by the "add task" form and the board import, so a task
# uploaded from a file obeys exactly the same rules as one typed in by hand.

def clean_title(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValueError("Title must be text.")
    title = raw.strip()
    if not title:
        raise ValueError("Title is required.")
    if len(title) > MAX_TITLE_LEN:
        raise ValueError(f"Title must be at most {MAX_TITLE_LEN} characters.")
    return title


def clean_priority(raw: Any) -> Priority:
    if raw is None or raw == "":
        return Priority.MEDIUM
    if isinstance(raw, str):
        try:
            return Priority[raw.strip().upper()]
        except KeyError:
            pass
    names = ", ".join(p.name for p in Priority)
    raise ValueError(f"Priority must be one of: {names}.")


def clean_due(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw.strip())
        except ValueError:
            pass
    raise ValueError("Due date must be a date in YYYY-MM-DD format.")


def clean_tags(raw: Any) -> set[str]:
    if raw is None:
        return set()
    if isinstance(raw, str):
        items = raw.split(",")
    elif isinstance(raw, list) and all(isinstance(t, str) for t in raw):
        items = raw
    else:
        raise ValueError("Tags must be a list of text values.")
    # The template renders tags as "#tag", so drop a leading "#" the user typed.
    tags = {t.strip().lstrip("#").strip() for t in items} - {""}
    if len(tags) > MAX_TAGS:
        raise ValueError(f"A task can have at most {MAX_TAGS} tags.")
    if any(len(t) > MAX_TAG_LEN for t in tags):
        raise ValueError(f"Tags must be at most {MAX_TAG_LEN} characters each.")
    return tags


def clean_created_at(raw: Any) -> datetime:
    if isinstance(raw, str):
        try:
            value = datetime.fromisoformat(raw.strip())
        except ValueError:
            pass
        else:
            # Tasks are sorted by created_at; mixing naive and aware datetimes
            # would crash the sort, so always store aware UTC values.
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)
    raise ValueError("created_at must be an ISO 8601 timestamp.")


# --- Board file (de)serialisation -------------------------------------------

def task_to_dict(task: Task) -> dict[str, Any]:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def task_from_dict(data: Any) -> Task:
    if not isinstance(data, dict):
        raise ValueError("each task must be an object.")
    done = data.get("done", False)
    if not isinstance(done, bool):
        raise ValueError('"done" must be true or false.')
    task = Task(
        title=clean_title(data.get("title")),
        priority=clean_priority(data.get("priority")),
        due=clean_due(data.get("due")),
        tags=clean_tags(data.get("tags")),
        done=done,
    )
    # Keep the original id so re-uploading a board updates tasks in place
    # instead of duplicating them. Anything that isn't one of our ids gets a
    # fresh one (ids end up in URLs, so we don't trust arbitrary strings).
    task_id = data.get("id")
    if isinstance(task_id, str) and _TASK_ID_RE.fullmatch(task_id):
        task.id = task_id
    if data.get("created_at") is not None:
        task.created_at = clean_created_at(data["created_at"])
    return task


def parse_board_file(raw: bytes) -> list[Task]:
    """Parse and fully validate an uploaded board file.

    Raises ValueError with a user-facing message. Nothing is imported unless
    every task in the file is valid.
    """
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("the file is not valid JSON.") from None
    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        raise ValueError("this is not a taskboard file.")
    if data.get("version") != EXPORT_VERSION:
        raise ValueError("this taskboard file version is not supported.")
    items = data.get("tasks")
    if not isinstance(items, list):
        raise ValueError('the file has no "tasks" list.')
    if len(items) > MAX_IMPORT_TASKS:
        raise ValueError(f"a board file can contain at most {MAX_IMPORT_TASKS} tasks.")
    tasks = []
    for number, item in enumerate(items, start=1):
        try:
            tasks.append(task_from_dict(item))
        except ValueError as exc:
            raise ValueError(f"task #{number}: {exc}") from None
    return tasks


# --- Routes -----------------------------------------------------------------

def render_index(*, error: str | None = None, form_values: dict[str, str] | None = None):
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        error=error,
        form_values=form_values or {},
        # Set after a task is added successfully; tells the page to throw
        # away the saved draft of the "new task" form.
        clear_draft=session.pop("clear_draft", False),
    )


@app.route("/")
def index():
    return render_index()


@app.post("/tasks")
def add_task():
    form = request.form
    try:
        task = Task(
            title=clean_title(form.get("title", "")),
            priority=clean_priority(form.get("priority")),
            due=clean_due(form.get("due")),
            tags=clean_tags(form.get("tags", "")),
        )
    except ValueError as exc:
        # Re-show the form with what the user typed so nothing is lost.
        return render_index(error=str(exc), form_values=form.to_dict()), 400
    workspace.add(task)
    session["clear_draft"] = True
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
        "name": workspace.name,
        "owner": workspace.owner,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [task_to_dict(t) for t in workspace.tasks.values()],
    }
    body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    slug = re.sub(r"[^A-Za-z0-9]+", "-", workspace.name).strip("-").lower() or "taskboard"
    return send_file(
        io.BytesIO(body),
        mimetype="application/json",
        as_attachment=True,
        download_name=f"{slug}-{date.today().isoformat()}.json",
        max_age=0,
        etag=False,
    )


@app.post("/import")
def import_board():
    upload = request.files.get("board_file")
    if upload is None or not upload.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))
    try:
        tasks = parse_board_file(upload.read())
    except ValueError as exc:
        flash(f"Import failed: {exc}", "error")
        return redirect(url_for("index"))

    if request.form.get("mode") == "replace":
        workspace.tasks.clear()
        verb = "Replaced board with"
    else:
        verb = "Imported"
    for task in tasks:
        workspace.add(task)
    flash(f"{verb} {len(tasks)} task{'s' if len(tasks) != 1 else ''}.", "success")
    return redirect(url_for("index"))


@app.errorhandler(413)
def upload_too_large(_error):
    flash("Import failed: the file is too large (max 1 MB).", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
