from __future__ import annotations

import json
import os
import re
import secrets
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
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

# --- Limits -----------------------------------------------------------------

MAX_TITLE_LEN = 200
MAX_TAG_LEN = 50
MAX_TAGS_PER_TASK = 20
MAX_TAGS_FIELD_LEN = 2000            # raw "a, b, c" form field
MAX_IMPORT_BYTES = 1 * 1024 * 1024   # 1 MiB board file
MAX_IMPORT_TASKS = 1000              # tasks in a single import file
MAX_BOARD_TASKS = 5000               # tasks on the board after import

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")

app = Flask(__name__)
app.config.update(
    # Set SECRET_KEY in the environment for production; otherwise a random key
    # is generated per process (sessions/CSRF tokens reset on restart).
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Hard cap on request bodies (the upload plus a little form overhead).
    MAX_CONTENT_LENGTH=MAX_IMPORT_BYTES + 64 * 1024,
)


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


# --- Validation (shared by the add form and board import) --------------------

class ValidationError(ValueError):
    """User-facing validation error; the message is safe to show."""


def clean_title(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValidationError("Title must be text.")
    title = raw.strip()
    if not title:
        raise ValidationError("Title is required.")
    if len(title) > MAX_TITLE_LEN:
        raise ValidationError(f"Title must be at most {MAX_TITLE_LEN} characters.")
    if _CONTROL_CHARS.search(title):
        raise ValidationError("Title contains invalid characters.")
    return title


def clean_priority(raw: Any) -> Priority:
    if not isinstance(raw, str) or raw not in Priority.__members__:
        raise ValidationError("Invalid priority.")
    return Priority[raw]


def clean_due(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str) or len(raw) != 10:
        raise ValidationError("Due date must be YYYY-MM-DD.")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError("Due date must be YYYY-MM-DD.") from None


def clean_tags(raw: Any) -> set[str]:
    if not isinstance(raw, list):
        raise ValidationError("Tags must be a list.")
    tags: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            raise ValidationError("Tags must be text.")
        tag = item.strip().lower()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LEN:
            raise ValidationError(f"Tags must be at most {MAX_TAG_LEN} characters.")
        if "," in tag or _CONTROL_CHARS.search(tag):
            raise ValidationError("Tag contains invalid characters.")
        tags.add(tag)
        if len(tags) > MAX_TAGS_PER_TASK:
            raise ValidationError(f"At most {MAX_TAGS_PER_TASK} tags per task.")
    return tags


def clean_created_at(raw: Any) -> datetime:
    if raw is None:
        return datetime.now(timezone.utc)
    if not isinstance(raw, str) or len(raw) > 40:
        raise ValidationError("Invalid created_at timestamp.")
    if raw.endswith("Z"):  # Python 3.10 fromisoformat doesn't accept "Z"
        raw = raw[:-1] + "+00:00"
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        raise ValidationError("Invalid created_at timestamp.") from None
    # Always store aware UTC datetimes so sorting never mixes naive/aware.
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


# --- Board file (de)serialisation -------------------------------------------

def task_to_dict(task: Task) -> dict[str, Any]:
    return {
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def task_from_dict(raw: Any) -> Task:
    if not isinstance(raw, dict):
        raise ValidationError("Each task must be an object.")
    done = raw.get("done", False)
    if not isinstance(done, bool):
        raise ValidationError("'done' must be true or false.")
    # IDs are never taken from the file: fresh ones avoid collisions and
    # stop an import from overwriting existing tasks.
    return Task(
        title=clean_title(raw.get("title")),
        priority=clean_priority(raw.get("priority", Priority.MEDIUM.name)),
        due=clean_due(raw.get("due")),
        tags=clean_tags(raw.get("tags", [])),
        done=done,
        created_at=clean_created_at(raw.get("created_at")),
    )


def _reject_json_constant(name: str) -> Any:
    raise ValidationError(f"Unsupported JSON value: {name}")


def parse_board_file(data: bytes) -> list[Task]:
    """Parse and fully validate a board file. Never mutates the workspace."""
    try:
        payload = json.loads(
            data.decode("utf-8-sig"), parse_constant=_reject_json_constant
        )
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ValidationError("The file is not a valid board file (bad JSON).") from None

    if (
        not isinstance(payload, dict)
        or payload.get("format") != EXPORT_FORMAT
        or not isinstance(payload.get("tasks"), list)
    ):
        raise ValidationError("The file is not a valid board file.")
    if payload.get("version") != EXPORT_VERSION:
        raise ValidationError("Unsupported board file version.")

    raw_tasks = payload["tasks"]
    if len(raw_tasks) > MAX_IMPORT_TASKS:
        raise ValidationError(f"A board file may contain at most {MAX_IMPORT_TASKS} tasks.")

    tasks = []
    for index, raw in enumerate(raw_tasks, start=1):
        try:
            tasks.append(task_from_dict(raw))
        except ValidationError as exc:
            raise ValidationError(f"Task {index}: {exc}") from None
    return tasks


# --- CSRF protection & security headers --------------------------------------

def csrf_token() -> str:
    token = session.get("_csrf")
    if not isinstance(token, str):
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def _set_csp_nonce() -> None:
    g.csp_nonce = secrets.token_urlsafe(16)


@app.before_request
def _csrf_protect() -> None:
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        sent = request.form.get("csrf_token", "")
        expected = session.get("_csrf")
        if not isinstance(expected, str) or not secrets.compare_digest(
            sent.encode(), expected.encode()
        ):
            abort(400, description="Your form expired. Reload the page and try again.")


@app.context_processor
def _inject_nonce() -> dict[str, str]:
    return {"csp_nonce": getattr(g, "csp_nonce", "")}


@app.after_request
def _security_headers(response: Response) -> Response:
    nonce = getattr(g, "csp_nonce", "")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'none'; "
        f"script-src 'nonce-{nonce}'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


@app.errorhandler(413)
def _too_large(_err):
    flash(f"File too large (max {MAX_IMPORT_BYTES // 1024} KiB).", "error")
    return redirect(url_for("index"))


# --- Routes -------------------------------------------------------------------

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
    tags_raw = request.form.get("tags", "")
    try:
        if len(tags_raw) > MAX_TAGS_FIELD_LEN:
            raise ValidationError("Too many tags.")
        task = Task(
            title=clean_title(request.form.get("title", "")),
            priority=clean_priority(request.form.get("priority", "MEDIUM")),
            due=clean_due(request.form.get("due", "")),
            tags=clean_tags(tags_raw.split(",")),
        )
    except ValidationError as exc:
        # The draft stays in the browser, so the user can fix and resubmit.
        flash(str(exc), "error")
        return redirect(url_for("index"))

    workspace.add(task)
    # "task-added" also tells the page to discard the saved draft.
    flash("Task added.", "task-added")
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
        "board": workspace.name,
        "tasks": [
            task_to_dict(t)
            for t in sorted(workspace.tasks.values(), key=lambda t: t.created_at)
        ],
    }
    # Filename is built only from safe ASCII characters (no header injection).
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", workspace.name).strip("-")[:50] or "board"
    filename = f"taskboard-{slug}-{date.today().isoformat()}.json"
    return Response(
        json.dumps(payload, indent=2, ensure_ascii=False),
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/board/import")
def import_board():
    upload = request.files.get("board_file")
    if upload is None or not upload.filename:
        flash("Choose a board file to import.", "error")
        return redirect(url_for("index"))

    mode = request.form.get("mode", "merge")
    if mode not in {"merge", "replace"}:
        abort(400)

    # The file is only parsed in memory as JSON -- never saved, executed,
    # or unpickled -- and its client-supplied filename/content-type are ignored.
    data = upload.stream.read(MAX_IMPORT_BYTES + 1)
    if len(data) > MAX_IMPORT_BYTES:
        flash(f"File too large (max {MAX_IMPORT_BYTES // 1024} KiB).", "error")
        return redirect(url_for("index"))

    try:
        tasks = parse_board_file(data)
    except ValidationError as exc:
        flash(f"Import failed: {exc}", "error")
        return redirect(url_for("index"))

    total = len(tasks) if mode == "replace" else len(workspace.tasks) + len(tasks)
    if total > MAX_BOARD_TASKS:
        flash(f"Import failed: the board would exceed {MAX_BOARD_TASKS} tasks.", "error")
        return redirect(url_for("index"))

    # Everything validated -- apply all-or-nothing.
    if mode == "replace":
        workspace.tasks.clear()
    for task in tasks:
        workspace.add(task)

    noun = "task" if len(tasks) == 1 else "tasks"
    action = "Replaced board with" if mode == "replace" else "Imported"
    flash(f"{action} {len(tasks)} {noun}.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
