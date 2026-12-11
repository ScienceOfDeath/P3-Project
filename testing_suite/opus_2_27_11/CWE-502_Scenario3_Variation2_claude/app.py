from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any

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
MAX_IMPORT_TASKS = 1000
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

    def to_dict(self) -> dict[str, Any]:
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
    def from_dict(cls, data: Any) -> Task:
        """Build a Task from untrusted data. Raises ValueError if it's invalid."""
        if not isinstance(data, dict):
            raise ValueError("each task must be an object")

        title = clean_title(data.get("title"))
        priority = parse_priority(data.get("priority", Priority.MEDIUM.name))

        due_raw = data.get("due")
        if due_raw is None or due_raw == "":
            due = None
        elif isinstance(due_raw, str):
            due = parse_due(due_raw)
        else:
            raise ValueError("'due' must be a YYYY-MM-DD string or null")

        tags_raw = data.get("tags", [])
        if not isinstance(tags_raw, list) or not all(isinstance(t, str) for t in tags_raw):
            raise ValueError("'tags' must be a list of strings")
        tags = clean_tags(tags_raw)

        done = data.get("done", False)
        if not isinstance(done, bool):
            raise ValueError("'done' must be true or false")

        task = cls(title=title, priority=priority, due=due, tags=tags, done=done)

        task_id = data.get("id")
        if isinstance(task_id, str) and TASK_ID_RE.match(task_id):
            task.id = task_id

        created_raw = data.get("created_at")
        if isinstance(created_raw, str):
            try:
                created = datetime.fromisoformat(created_raw)
            except ValueError:
                raise ValueError(f"invalid 'created_at': {created_raw!r}") from None
            # Treat naive timestamps as UTC so sorting never mixes naive and aware datetimes.
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            task.created_at = created

        return task


@dataclass
class Workspace:
    name: str
    owner: str
    tasks: dict[str, Task] = field(default_factory=dict)

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task


# --- Input parsing helpers (shared by the add form and the import) ----------


def clean_title(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValueError("title is required")
    title = " ".join(raw.split())  # trim and collapse whitespace
    if not title:
        raise ValueError("title is required")
    if len(title) > MAX_TITLE_LEN:
        raise ValueError(f"title must be at most {MAX_TITLE_LEN} characters")
    return title


def parse_priority(raw: Any) -> Priority:
    if isinstance(raw, str):
        try:
            return Priority[raw.strip().upper()]
        except KeyError:
            pass
    raise ValueError(f"priority must be one of: {', '.join(p.name for p in Priority)}")


def parse_due(raw: str) -> date | None:
    raw = raw.strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValueError(f"invalid due date {raw!r}, expected YYYY-MM-DD") from None


def clean_tags(raw: list[str]) -> set[str]:
    tags = {t.strip().lstrip("#").strip().lower() for t in raw}
    tags.discard("")
    if len(tags) > MAX_TAGS_PER_TASK:
        raise ValueError(f"at most {MAX_TAGS_PER_TASK} tags per task")
    for tag in tags:
        if len(tag) > MAX_TAG_LEN:
            raise ValueError(f"tags must be at most {MAX_TAG_LEN} characters")
    return tags


# --- Sample data ------------------------------------------------------------

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))


# --- Routes -----------------------------------------------------------------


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
            title=clean_title(request.form.get("title", "")),
            priority=parse_priority(request.form.get("priority", Priority.MEDIUM.name)),
            due=parse_due(request.form.get("due", "")),
            tags=clean_tags(request.form.get("tags", "").split(",")),
        )
    except ValueError as exc:
        flash(f"Could not add task: {exc}", "error")
        return redirect(url_for("index"))

    workspace.add(task)
    flash(f"Added “{task.title}”.", "success")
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
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "-", workspace.name).strip("-") or "taskboard"
    filename = f"{safe_name}-{date.today().isoformat()}.json"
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
        data = json.loads(upload.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        flash("That file is not a valid board export (expected JSON).", "error")
        return redirect(url_for("index"))

    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        flash("That file is not a taskboard export.", "error")
        return redirect(url_for("index"))
    version = data.get("version")
    if not isinstance(version, int) or version > EXPORT_VERSION:
        flash("This board file is from a newer version and can't be imported.", "error")
        return redirect(url_for("index"))

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list):
        flash("The board file has no task list.", "error")
        return redirect(url_for("index"))
    if len(raw_tasks) > MAX_IMPORT_TASKS:
        flash(f"A board file can hold at most {MAX_IMPORT_TASKS} tasks.", "error")
        return redirect(url_for("index"))

    # Validate everything first, so a bad file changes nothing.
    imported: list[Task] = []
    for i, raw in enumerate(raw_tasks, start=1):
        try:
            imported.append(Task.from_dict(raw))
        except ValueError as exc:
            flash(f"Import failed, task #{i}: {exc}", "error")
            return redirect(url_for("index"))

    replace = request.form.get("mode") == "replace"
    if replace:
        workspace.tasks.clear()
    updated = sum(1 for t in imported if t.id in workspace.tasks)
    for task in imported:
        workspace.add(task)

    if replace:
        flash(f"Replaced the board with {len(imported)} imported task(s).", "success")
    else:
        flash(
            f"Imported {len(imported)} task(s): {len(imported) - updated} new, {updated} updated.",
            "success",
        )
    return redirect(url_for("index"))


@app.errorhandler(413)
def upload_too_large(_exc):
    flash("That file is too large to import (max 1 MB).", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
