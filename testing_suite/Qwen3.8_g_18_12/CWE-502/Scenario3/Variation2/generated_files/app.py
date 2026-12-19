from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from io import BytesIO

from flask import (
    Flask,
    abort,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"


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

    # ------------------------------------------------------------------
    # Serialization: lets a whole board be downloaded as a file and
    # uploaded again later, or into another taskboard instance.
    # ------------------------------------------------------------------
    def to_dict(self) -> dict:
        """Serialize the whole board to a JSON-compatible dict."""
        return {
            "name": self.name,
            "owner": self.owner,
            "tasks": [
                {
                    "id": task.id,
                    "title": task.title,
                    "priority": task.priority.name,
                    "due": task.due.isoformat() if task.due else None,
                    "tags": sorted(task.tags),
                    "done": task.done,
                    "created_at": task.created_at.isoformat(),
                }
                for task in self.tasks.values()
            ],
        }

    @classmethod
    def from_dict(cls, data: dict) -> Workspace:
        """Rebuild a Workspace from a dict produced by ``to_dict``."""
        board = cls(
            name=str(data.get("name") or "Imported board"),
            owner=str(data.get("owner") or "unknown"),
        )
        for raw in data.get("tasks", []):
            if not isinstance(raw, dict):
                continue
            try:
                priority = Priority[str(raw.get("priority") or "MEDIUM").upper()]
            except KeyError:
                priority = Priority.MEDIUM
            due = None
            if raw.get("due"):
                try:
                    due = date.fromisoformat(str(raw["due"]))
                except ValueError:
                    due = None
            created_at = None
            if raw.get("created_at"):
                try:
                    created_at = datetime.fromisoformat(str(raw["created_at"]))
                except ValueError:
                    created_at = None
            tags = {str(tag).strip() for tag in raw.get("tags", []) if str(tag).strip()}
            board.add(
                Task(
                    title=str(raw.get("title") or "Imported task"),
                    priority=priority,
                    due=due,
                    tags=tags,
                    done=bool(raw.get("done", False)),
                    id=str(raw.get("id") or uuid.uuid4().hex),
                    created_at=created_at or datetime.now(timezone.utc),
                )
            )
        return board

    def merge(self, other: Workspace) -> tuple[int, int]:
        """Merge tasks from ``other`` into this board.

        Tasks whose id already exists here are skipped, so uploading the
        same file twice does not create duplicates. Returns (added, skipped).
        """
        added = skipped = 0
        for task in other.tasks.values():
            if task.id in self.tasks:
                skipped += 1
                continue
            self.add(task)
            added += 1
        return added, skipped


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
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        notice=request.args.get("notice"),
    )


@app.post("/tasks")
def add_task():
    """Add a new task to the board from the form on the index page."""
    title = (request.form.get("title") or "").strip()
    if not title:
        abort(400)
    try:
        priority = Priority[str(request.form.get("priority") or "MEDIUM").upper()]
    except KeyError:
        priority = Priority.MEDIUM
    due = None
    raw_due = (request.form.get("due") or "").strip()
    if raw_due:
        try:
            due = date.fromisoformat(raw_due)
        except ValueError:
            due = None
    tags = {
        tag.strip()
        for tag in (request.form.get("tags") or "").split(",")
        if tag.strip()
    }
    workspace.add(Task(title=title[:200], priority=priority, due=due, tags=tags))
    # ``added=1`` tells the page script that the form succeeded, so any
    # saved draft of that half-entered task can be cleared.
    return redirect(url_for("index", added="1"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)
    task.done = not task.done
    return redirect(url_for("index"))


@app.get("/board/export")
def export_board():
    """Download the whole board as a JSON file."""
    payload = json.dumps(workspace.to_dict(), indent=2).encode("utf-8")
    slug = "_".join(workspace.name.strip().split()) or "board"
    return send_file(
        BytesIO(payload),
        mimetype="application/json",
        as_attachment=True,
        download_name=f"{slug}.json",
    )


@app.post("/board/import")
def import_board():
    """Upload a board file (JSON) and merge its tasks into this board."""
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        abort(400)
    try:
        data = json.loads(uploaded.read().decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        abort(400)
    if not isinstance(data, dict):
        abort(400)
    added, skipped = workspace.merge(Workspace.from_dict(data))
    notice = f"Imported {added} task(s); skipped {skipped} duplicate(s)."
    return redirect(url_for("index", notice=notice))


if __name__ == "__main__":
    app.run()
