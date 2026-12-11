from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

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
MAX_TAGS = 20
MAX_TAG_LEN = 40
MAX_IMPORT_TASKS = 1000
MAX_UPLOAD_BYTES = 1024 * 1024  # 1 MiB

EXPORT_FORMAT = "taskboard"
EXPORT_VERSION = 1

app = Flask(__name__)
# Never ship a hard-coded key: take it from the environment, otherwise use a
# random per-process key (sessions/CSRF tokens then reset on restart).
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES  # Rejects bigger bodies with 413
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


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


# --- Validation shared by the form and the importer --------------------------
class ValidationError(ValueError):
    """User-facing validation failure (message is safe to display)."""


_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def clean_text(value: object, what: str, max_len: int) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"{what} must be text.")
    value = value.strip()
    if not value:
        raise ValidationError(f"{what} must not be empty.")
    if len(value) > max_len:
        raise ValidationError(f"{what} must be at most {max_len} characters.")
    if _CONTROL_CHARS.search(value):
        raise ValidationError(f"{what} contains invalid characters.")
    try:
        # JSON can carry lone surrogates that would crash page rendering later.
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValidationError(f"{what} contains invalid characters.") from None
    return value


def clean_tags(raw_tags: list[object]) -> set[str]:
    tags = set()
    for raw in raw_tags:
        if isinstance(raw, str) and not raw.strip():
            continue
        tags.add(clean_text(raw, "Tag", MAX_TAG_LEN).lower())
    if len(tags) > MAX_TAGS:
        raise ValidationError(f"A task can have at most {MAX_TAGS} tags.")
    return tags


def parse_priority(value: object) -> Priority:
    if not isinstance(value, str) or value not in Priority.__members__:
        raise ValidationError("Invalid priority.")
    return Priority[value]


def parse_due(value: object) -> date | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValidationError("Invalid due date.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError("Invalid due date.") from None


def parse_created_at(value: object) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if not isinstance(value, str) or len(value) > 64:
        raise ValidationError("Invalid creation timestamp.")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValidationError("Invalid creation timestamp.") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


# --- Board (de)serialisation --------------------------------------------------
def task_to_dict(task: Task) -> dict:
    return {
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def task_from_dict(data: object) -> Task:
    if not isinstance(data, dict):
        raise ValidationError("Each task must be an object.")
    tags = data.get("tags", [])
    if not isinstance(tags, list):
        raise ValidationError("Task tags must be a list.")
    done = data.get("done", False)
    if not isinstance(done, bool):
        raise ValidationError("Task 'done' must be true or false.")
    # Imported tasks always get a fresh server-generated id; ids in the file are
    # ignored so an upload can never overwrite or collide with existing tasks.
    return Task(
        title=clean_text(data.get("title"), "Title", MAX_TITLE_LEN),
        priority=parse_priority(data.get("priority", Priority.MEDIUM.name)),
        due=parse_due(data.get("due")),
        tags=clean_tags(tags),
        done=done,
        created_at=parse_created_at(data.get("created_at")),
    )


def board_from_json(raw: bytes) -> list[Task]:
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ValidationError("The file is not valid board JSON.") from None

    if not isinstance(payload, dict) or payload.get("format") != EXPORT_FORMAT:
        raise ValidationError("The file is not a task board export.")
    if payload.get("version") != EXPORT_VERSION:
        raise ValidationError("Unsupported board file version.")
    tasks = payload.get("tasks")
    if not isinstance(tasks, list):
        raise ValidationError("The board file has no task list.")
    if len(tasks) > MAX_IMPORT_TASKS:
        raise ValidationError(f"A board file can contain at most {MAX_IMPORT_TASKS} tasks.")

    parsed = []
    for i, item in enumerate(tasks, start=1):
        try:
            parsed.append(task_from_dict(item))
        except ValidationError as exc:
            raise ValidationError(f"Task #{i}: {exc}") from None
    return parsed


def safe_filename(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-")[:50] or "board"
    return f"{slug}-{date.today().isoformat()}.json"


# --- Security plumbing ----------------------------------------------------------
def csrf_token() -> str:
    token = session.get("_csrf")
    if not token:
        token = session["_csrf"] = secrets.token_urlsafe(32)
    return token


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def security_before_request():
    g.csp_nonce = secrets.token_urlsafe(16)
    if request.method == "POST":
        sent = request.form.get("_csrf", "")
        expected = session.get("_csrf", "")
        if not expected or not hmac.compare_digest(sent.encode(), expected.encode()):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


@app.context_processor
def inject_nonce():
    return {"csp_nonce": g.get("csp_nonce", "")}


@app.after_request
def security_headers(response: Response) -> Response:
    nonce = g.get("csp_nonce", "")
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        f"script-src 'nonce-{nonce}'; "
        "style-src 'self' 'unsafe-inline'; "
        "object-src 'none'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


@app.errorhandler(413)
def too_large(_exc):
    flash(f"Upload rejected: files may be at most {MAX_UPLOAD_BYTES // 1024} KiB.", "error")
    return redirect(url_for("index"))


# --- Routes ------------------------------------------------------------------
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
        max_title_len=MAX_TITLE_LEN,
    )


@app.post("/tasks")
def add_task():
    try:
        task = Task(
            title=clean_text(request.form.get("title", ""), "Title", MAX_TITLE_LEN),
            priority=parse_priority(request.form.get("priority", "MEDIUM")),
            due=parse_due(request.form.get("due", "")),
            tags=clean_tags(request.form.get("tags", "").split(",")),
        )
    except ValidationError as exc:
        abort(400, description=str(exc))
    workspace.add(task)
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
        "board": {"name": workspace.name},
        "tasks": [task_to_dict(t) for t in workspace.tasks.values()],
    }
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    return Response(
        body,
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_filename(workspace.name)}"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/board/import")
def import_board():
    mode = request.form.get("mode", "merge")
    if mode not in ("merge", "replace"):
        abort(400)

    upload = request.files.get("file")
    if upload is None or not upload.filename:
        flash("Choose a board file to upload.", "error")
        return redirect(url_for("index"))

    raw = upload.stream.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        return too_large(None)

    try:
        tasks = board_from_json(raw)
    except ValidationError as exc:
        flash(f"Import failed: {exc}", "error")
        return redirect(url_for("index"))

    # Everything is validated before the board is touched, so a bad file
    # never leaves the board half-imported.
    if mode == "replace":
        workspace.tasks = {t.id: t for t in tasks}
    else:
        for t in tasks:
            workspace.add(t)
    flash(f"Imported {len(tasks)} task(s) ({mode}).", "info")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
